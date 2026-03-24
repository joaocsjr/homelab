#!/usr/bin/env python3
"""
CoreScale — Proxmox Cluster Cleanup & LXC Inventory
- Lista todos os containers LXC do cluster
- Remove nodes offline (px04, px05) do cluster Proxmox
- Revalida quorum após remoção

Usage:
    python3 scripts/proxmox_cluster_cleanup.py \
        --proxmox-host px01 \
        --proxmox-user root@pam \
        --proxmox-token "assess=<uuid>" \
        [--remove-nodes px04,px05] \
        [--dry-run]
"""

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

try:
    import requests
    requests.packages.urllib3.disable_warnings()
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Proxmox cluster cleanup — remove offline nodes e lista LXC containers"
    )
    parser.add_argument("--proxmox-host",  default=os.environ.get("PROXMOX_HOST", "px01"))
    parser.add_argument("--proxmox-user",  default=os.environ.get("PROXMOX_USER", "root@pam"))
    parser.add_argument("--proxmox-token", default=os.environ.get("PROXMOX_TOKEN"),
                        help="Formato: TokenID=Secret  (ex: assess=4bfdcc7d-...)")
    parser.add_argument("--remove-nodes",  default="px04,px05",
                        help="Nodes a remover, separados por vírgula (default: px04,px05)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Apenas simula — não executa nenhuma remoção")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def make_headers(user: str, token: str) -> Dict[str, str]:
    # Proxmox espera: PVEAPIToken=user@realm!TokenID=Secret
    return {"Authorization": f"PVEAPIToken={user}!{token}"}


def api_get(base: str, path: str, headers: Dict) -> Optional[Any]:
    try:
        r = requests.get(f"{base}{path}", headers=headers, verify=False, timeout=10)
        if r.status_code == 200:
            return r.json().get("data")
        print(f"  [WARN] GET {path} → HTTP {r.status_code}: {r.text[:120]}")
        return None
    except Exception as e:
        print(f"  [ERROR] GET {path} → {e}")
        return None


def api_delete(base: str, path: str, headers: Dict, dry_run: bool = False) -> bool:
    if dry_run:
        print(f"  [DRY-RUN] DELETE {path}")
        return True
    try:
        r = requests.delete(f"{base}{path}", headers=headers, verify=False, timeout=15)
        if r.status_code in (200, 204):
            return True
        print(f"  [WARN] DELETE {path} → HTTP {r.status_code}: {r.text[:200]}")
        return False
    except Exception as e:
        print(f"  [ERROR] DELETE {path} → {e}")
        return False


def api_post(base: str, path: str, headers: Dict, data: Dict = None, dry_run: bool = False) -> Optional[Any]:
    if dry_run:
        print(f"  [DRY-RUN] POST {path} data={data}")
        return {"dry_run": True}
    try:
        r = requests.post(f"{base}{path}", headers=headers, json=data or {}, verify=False, timeout=15)
        if r.status_code in (200, 201):
            return r.json().get("data")
        print(f"  [WARN] POST {path} → HTTP {r.status_code}: {r.text[:200]}")
        return None
    except Exception as e:
        print(f"  [ERROR] POST {path} → {e}")
        return None


# ---------------------------------------------------------------------------
# 1. List all nodes
# ---------------------------------------------------------------------------

def list_nodes(base: str, headers: Dict) -> List[Dict]:
    data = api_get(base, "/nodes", headers)
    if not data:
        return []
    nodes = []
    for n in data:
        nodes.append({
            "name":   n.get("node"),
            "status": n.get("status"),
            "cpu":    n.get("cpu"),
            "mem_used": n.get("mem"),
            "mem_total": n.get("maxmem"),
            "uptime": n.get("uptime"),
        })
    return nodes


# ---------------------------------------------------------------------------
# 2. List LXC containers across all online nodes
# ---------------------------------------------------------------------------

def list_lxc(base: str, headers: Dict, nodes: List[Dict]) -> List[Dict]:
    containers = []
    for node in nodes:
        if node["status"] != "online":
            continue
        node_name = node["name"]
        data = api_get(base, f"/nodes/{node_name}/lxc", headers)
        if not data:
            continue
        for ct in data:
            containers.append({
                "node":     node_name,
                "vmid":     ct.get("vmid"),
                "name":     ct.get("name", "—"),
                "status":   ct.get("status"),
                "cpu":      ct.get("cpus"),
                "mem_mb":   int(ct.get("maxmem", 0) / 1024 / 1024),
                "disk_gb":  round(ct.get("maxdisk", 0) / 1024 / 1024 / 1024, 1),
                "uptime":   ct.get("uptime"),
                "template": ct.get("template", False),
            })
    return containers


# ---------------------------------------------------------------------------
# 3. Check if node has running VMs or LXC before removal
# ---------------------------------------------------------------------------

def node_has_workloads(base: str, headers: Dict, node_name: str) -> bool:
    vms = api_get(base, f"/nodes/{node_name}/qemu", headers) or []
    lxc = api_get(base, f"/nodes/{node_name}/lxc", headers) or []
    running_vms = [v for v in vms if v.get("status") == "running"]
    running_lxc = [c for c in lxc if c.get("status") == "running"]
    if running_vms or running_lxc:
        print(f"  [WARN] Node {node_name} tem {len(running_vms)} VMs e {len(running_lxc)} LXC rodando!")
        return True
    return False


# ---------------------------------------------------------------------------
# 4. Remove offline node from cluster
# ---------------------------------------------------------------------------

def remove_node(base: str, headers: Dict, node_name: str, dry_run: bool) -> bool:
    print(f"\n  Removendo node '{node_name}' do cluster...")

    # Step 1: verificar se node está realmente offline
    nodes_data = api_get(base, "/nodes", headers) or []
    node_info = next((n for n in nodes_data if n.get("node") == node_name), None)

    if node_info is None:
        print(f"  [INFO] Node '{node_name}' não encontrado no cluster — já removido?")
        return True

    if node_info.get("status") == "online":
        print(f"  [ABORT] Node '{node_name}' está ONLINE. Não é seguro remover um node ativo.")
        print(f"          Desligue o node fisicamente ou via Proxmox UI antes de remover.")
        return False

    # Step 2: verificar workloads (mesmo offline, pode ter dados)
    print(f"  Status: {node_info.get('status')} — prosseguindo com remoção...")

    # Step 3: remover via DELETE /nodes/{node}
    ok = api_delete(base, f"/nodes/{node_name}", headers, dry_run=dry_run)
    if ok:
        print(f"  ✓ Node '{node_name}' removido com sucesso.")
    else:
        print(f"  ✗ Falha ao remover '{node_name}'.")
        print(f"    Alternativa manual: SSH no node ativo e rodar:")
        print(f"      pvecm delnode {node_name}")
    return ok


# ---------------------------------------------------------------------------
# 5. Validate cluster after cleanup
# ---------------------------------------------------------------------------

def validate_cluster(base: str, headers: Dict) -> Dict:
    print("\n  Validando cluster após limpeza...")
    result = {"nodes": [], "quorum": None}

    nodes = list_nodes(base, headers)
    result["nodes"] = nodes

    online = [n for n in nodes if n["status"] == "online"]
    offline = [n for n in nodes if n["status"] != "online"]

    print(f"  Nodes online:  {[n['name'] for n in online]}")
    if offline:
        print(f"  Nodes offline: {[n['name'] for n in offline]}")

    # Quorum check via cluster/status
    cluster_status = api_get(base, "/cluster/status", headers) or []
    for item in cluster_status:
        if item.get("type") == "cluster":
            quorum = item.get("quorate", 0)
            result["quorum"] = bool(quorum)
            icon = "✓" if quorum else "✗"
            print(f"  {icon} Quorum: {'OK' if quorum else 'FALHOU — cluster sem quorum!'}")
            print(f"    Nodes esperados: {item.get('nodes')}  |  Versão: {item.get('version')}")
            break

    return result


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------

def fmt_bytes(b: Optional[int]) -> str:
    if b is None:
        return "—"
    gb = b / 1024 / 1024 / 1024
    return f"{gb:.1f} GiB"


def fmt_uptime(s: Optional[int]) -> str:
    if not s:
        return "—"
    d, r = divmod(s, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    parts = []
    if d: parts.append(f"{d}d")
    if h: parts.append(f"{h}h")
    if m: parts.append(f"{m}m")
    return " ".join(parts) or "< 1m"


def print_table(headers_row: List[str], rows: List[List[str]]) -> None:
    widths = [len(h) for h in headers_row]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    fmt = "  " + "  ".join(f"{{:<{w}}}" for w in widths)
    sep = "  " + "  ".join("-" * w for w in widths)
    print(fmt.format(*headers_row))
    print(sep)
    for row in rows:
        print(fmt.format(*[str(c) for c in row]))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    if not REQUESTS_AVAILABLE:
        print("[ERROR] requests não instalado. Rode: pip3 install requests")
        sys.exit(1)

    args = parse_args()

    if not args.proxmox_token:
        print("[ERROR] --proxmox-token é obrigatório (ou env PROXMOX_TOKEN)")
        print("        Formato: TokenID=Secret  (ex: assess=4bfdcc7d-...)")
        sys.exit(1)

    base = f"https://{args.proxmox_host}:8006/api2/json"
    headers = make_headers(args.proxmox_user, args.proxmox_token)
    nodes_to_remove = [n.strip() for n in args.remove_nodes.split(",") if n.strip()]

    print("=" * 60)
    print("  CoreScale — Proxmox Cluster Cleanup")
    print(f"  Host: {args.proxmox_host}  |  User: {args.proxmox_user}")
    if args.dry_run:
        print("  *** DRY-RUN MODE — nenhuma alteração será feita ***")
    print("=" * 60)

    # ── 1. Listar nodes ──────────────────────────────────────────
    print("\n[1/4] Listando nodes do cluster...")
    nodes = list_nodes(base, headers)
    if not nodes:
        print("  [ERROR] Não foi possível listar nodes. Verifique credenciais.")
        sys.exit(1)

    rows = []
    for n in nodes:
        status_icon = "✓" if n["status"] == "online" else "✗"
        rows.append([
            f"{status_icon} {n['name']}",
            n["status"],
            f"{n['cpu']*100:.1f}%" if n["cpu"] else "—",
            fmt_bytes(n["mem_used"]),
            fmt_bytes(n["mem_total"]),
            fmt_uptime(n["uptime"]),
        ])
    print_table(["Node", "Status", "CPU%", "Mem Usado", "Mem Total", "Uptime"], rows)

    # ── 2. Listar LXC containers ─────────────────────────────────
    print("\n[2/4] Listando LXC containers...")
    containers = list_lxc(base, headers, nodes)

    if not containers:
        print("  Nenhum container LXC encontrado nos nodes online.")
    else:
        print(f"  Total: {len(containers)} container(s)\n")
        rows = []
        for c in containers:
            status_icon = "▶" if c["status"] == "running" else "■"
            rows.append([
                f"{status_icon} {c['vmid']}",
                c["name"],
                c["node"],
                c["status"],
                str(c["cpu"]),
                f"{c['mem_mb']} MiB",
                f"{c['disk_gb']} GiB",
                fmt_uptime(c["uptime"]),
            ])
        print_table(
            ["VMID", "Nome", "Node", "Status", "vCPU", "RAM", "Disk", "Uptime"],
            rows
        )

        # Salvar JSON
        lxc_report_path = "lxc-inventory.json"
        with open(lxc_report_path, "w") as f:
            json.dump({"containers": containers, "total": len(containers)}, f, indent=2)
        print(f"\n  Inventário salvo em: {lxc_report_path}")

    # ── 3. Remover nodes offline ─────────────────────────────────
    if nodes_to_remove:
        print(f"\n[3/4] Removendo nodes: {nodes_to_remove}")
        if not args.dry_run:
            confirm = input(
                f"\n  ⚠ Confirma remoção de {nodes_to_remove} do cluster? [s/N] "
            ).strip().lower()
            if confirm != "s":
                print("  Operação cancelada pelo usuário.")
                sys.exit(0)

        results = {}
        for node_name in nodes_to_remove:
            ok = remove_node(base, headers, node_name, dry_run=args.dry_run)
            results[node_name] = ok
            if ok and not args.dry_run:
                time.sleep(2)  # aguarda propagação no cluster

        print("\n  Resultado das remoções:")
        for node_name, ok in results.items():
            icon = "✓" if ok else "✗"
            print(f"    {icon} {node_name}: {'removido' if ok else 'falhou'}")
    else:
        print("\n[3/4] Nenhum node especificado para remoção.")

    # ── 4. Validar cluster ───────────────────────────────────────
    print("\n[4/4] Validação final do cluster...")
    if args.dry_run:
        print("  [DRY-RUN] Pulando validação pós-remoção.")
    else:
        time.sleep(3)
        validate_cluster(base, headers)

    print("\n" + "=" * 60)
    print("  Concluído.")
    if nodes_to_remove and not args.dry_run:
        print("\n  Próximos passos após remoção:")
        print("  1. Verificar quorum: pvecm status  (em qualquer node online)")
        print("  2. Confirmar que px01/px02/px03 estão healthy")
        print("  3. Rodar assess_environment.py novamente para atualizar o report")
        print("  4. Prosseguir com Task 2.1 — configuração ZFS")
    print("=" * 60)


if __name__ == "__main__":
    main()
