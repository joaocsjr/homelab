#!/usr/bin/env python3
"""
enable_ksm.py — Habilita KSM/TPS (Kernel Same-page Merging / Transparent Page Sharing)
em todos os nodes do cluster Proxmox via SSH.

TPS no contexto Proxmox = KSM (Kernel Same-page Merging), o mecanismo do Linux que
permite que páginas de memória idênticas entre VMs sejam compartilhadas, reduzindo
o uso efetivo de RAM.

Uso:
  python3 scripts/enable_ksm.py --proxmox-host px01 --proxmox-user root@pam \
      --proxmox-token "assess=<uuid>" [--dry-run]

O script:
  1. Lista os nodes do cluster via API Proxmox
  2. Resolve o IP de management de cada node (vmbr0)
  3. Conecta via SSH em cada node e:
     a. Habilita KSM imediatamente (sysfs)
     b. Persiste a configuração via /etc/rc.local ou systemd unit
     c. Configura parâmetros de agressividade do KSM
  4. Exibe um resumo do estado KSM em cada node
"""

import argparse
import json
import subprocess
import sys
import urllib.request
import urllib.error
import ssl
import time
from typing import Optional, Tuple

# ---------------------------------------------------------------------------
# Proxmox API helpers
# ---------------------------------------------------------------------------

def _api_get(base_url: str, path: str, headers: dict) -> dict:
    url = f"{base_url}{path}"
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, context=ctx, timeout=15) as resp:
        return json.loads(resp.read())["data"]


def get_nodes(base_url: str, headers: dict) -> list[dict]:
    """Retorna lista de nodes online do cluster."""
    nodes = _api_get(base_url, "/nodes", headers)
    return [n for n in nodes if n.get("status") == "online"]


def get_node_network(base_url: str, headers: dict, node: str) -> Optional[str]:
    """Retorna o IP do vmbr0 (management) do node."""
    try:
        ifaces = _api_get(base_url, f"/nodes/{node}/network", headers)
        for iface in ifaces:
            if iface.get("iface") == "vmbr0" and iface.get("address"):
                return iface["address"]
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# SSH helpers
# ---------------------------------------------------------------------------

SSH_OPTS = [
    "-o", "StrictHostKeyChecking=no",
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=10",
]


def ssh_run(host: str, user: str, cmd: str, key: Optional[str] = None,
            port: int = 22, dry_run: bool = False) -> Tuple[int, str, str]:
    """Executa um comando via SSH. Retorna (returncode, stdout, stderr)."""
    if dry_run:
        print(f"  [DRY-RUN] ssh {user}@{host} '{cmd}'")
        return 0, "", ""

    ssh_cmd = ["ssh"] + SSH_OPTS + ["-p", str(port)]
    if key:
        ssh_cmd += ["-i", key]
    ssh_cmd += [f"{user}@{host}", cmd]

    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=30)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


# ---------------------------------------------------------------------------
# KSM configuration
# ---------------------------------------------------------------------------

# Parâmetros KSM recomendados para homelab com VMs densas
KSM_PARAMS = {
    "run":              "1",    # 1 = ativo, 0 = parado
    "merge_across_nodes": "1",  # mesclar páginas entre NUMA nodes
    "sleep_millisecs":  "200",  # intervalo entre scans (ms) — menor = mais agressivo
    "pages_to_scan":    "1000", # páginas por ciclo de scan
}

KSM_SYSFS = "/sys/kernel/mm/ksm"

# Systemd unit para persistência
SYSTEMD_UNIT = """\
[Unit]
Description=Enable KSM (Kernel Same-page Merging) for Proxmox TPS
After=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash -c 'echo 1 > /sys/kernel/mm/ksm/run && \\
  echo 1 > /sys/kernel/mm/ksm/merge_across_nodes && \\
  echo 200 > /sys/kernel/mm/ksm/sleep_millisecs && \\
  echo 1000 > /sys/kernel/mm/ksm/pages_to_scan'
ExecStop=/bin/bash -c 'echo 0 > /sys/kernel/mm/ksm/run'

[Install]
WantedBy=multi-user.target
"""


def enable_ksm_on_node(host: str, user: str, node_name: str,
                        key: Optional[str], port: int, dry_run: bool) -> dict:
    """
    Habilita KSM no node via SSH.
    Retorna dict com status e detalhes.
    """
    result = {"node": node_name, "host": host, "steps": [], "success": False}

    def step(label: str, cmd: str) -> tuple[bool, str]:
        rc, out, err = ssh_run(host, user, cmd, key, port, dry_run)
        ok = rc == 0
        msg = out if ok else (err or out)
        result["steps"].append({"label": label, "ok": ok, "msg": msg})
        return ok, msg

    # 1. Verificar se KSM está disponível no kernel
    ok, out = step("Verificar KSM no kernel", f"test -d {KSM_SYSFS} && echo yes || echo no")
    if not dry_run and out == "no":
        result["steps"].append({"label": "KSM não disponível", "ok": False,
                                 "msg": "Kernel sem suporte a KSM — requer CONFIG_KSM=y"})
        return result

    # 2. Aplicar parâmetros KSM imediatamente via sysfs
    for param, value in KSM_PARAMS.items():
        step(f"Setar ksm/{param}={value}", f"echo {value} > {KSM_SYSFS}/{param}")

    # 3. Criar systemd unit para persistência após reboot
    unit_content = SYSTEMD_UNIT.replace("'", "'\\''")  # escape single quotes
    step("Criar systemd unit ksm.service",
         f"cat > /etc/systemd/system/ksm.service << 'EOFUNIT'\n{SYSTEMD_UNIT}EOFUNIT")

    step("Recarregar systemd daemon", "systemctl daemon-reload")
    step("Habilitar ksm.service no boot", "systemctl enable ksm.service")

    # 4. Ler estado atual para confirmar
    ok, pages_shared = step("Ler pages_shared", f"cat {KSM_SYSFS}/pages_shared 2>/dev/null || echo 0")
    ok, pages_unshared = step("Ler pages_unshared", f"cat {KSM_SYSFS}/pages_unshared 2>/dev/null || echo 0")
    ok, run_state = step("Ler estado run", f"cat {KSM_SYSFS}/run 2>/dev/null || echo ?")

    result["ksm_state"] = {
        "run": run_state,
        "pages_shared": pages_shared,
        "pages_unshared": pages_unshared,
    }
    result["success"] = all(s["ok"] for s in result["steps"])
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        description="Habilita KSM/TPS em todos os nodes do cluster Proxmox"
    )
    p.add_argument("--proxmox-host", default="px01", help="Host Proxmox (default: px01)")
    p.add_argument("--proxmox-user", default="root@pam")
    p.add_argument("--proxmox-token", required=True,
                   help="Token no formato TokenID=Secret (ex: assess=uuid)")
    p.add_argument("--ssh-user", default="root", help="Usuário SSH nos nodes (default: root)")
    p.add_argument("--ssh-key", default=None, help="Caminho para chave SSH privada (opcional)")
    p.add_argument("--ssh-port", type=int, default=22)
    p.add_argument("--dry-run", action="store_true",
                   help="Simula as operações sem executar nada")
    return p.parse_args()


def main():
    args = parse_args()

    base_url = f"https://{args.proxmox_host}:8006/api2/json"
    token_id, token_secret = args.proxmox_token.split("=", 1)
    headers = {
        "Authorization": f"PVEAPIToken={args.proxmox_user}!{token_id}={token_secret}"
    }

    print("=" * 60)
    print("  Proxmox KSM/TPS Enabler")
    print("=" * 60)
    if args.dry_run:
        print("  [DRY-RUN] Nenhuma alteração será feita\n")

    # 1. Listar nodes
    print(f"[1/3] Listando nodes em {args.proxmox_host}...")
    try:
        nodes = get_nodes(base_url, headers)
    except Exception as e:
        print(f"  ERRO ao conectar na API Proxmox: {e}")
        sys.exit(1)

    if not nodes:
        print("  Nenhum node online encontrado.")
        sys.exit(0)

    print(f"  {len(nodes)} node(s) online: {', '.join(n['node'] for n in nodes)}\n")

    # 2. Resolver IPs dos nodes
    print("[2/3] Resolvendo IPs de management (vmbr0)...")
    node_hosts = {}
    for n in nodes:
        name = n["node"]
        ip = get_node_network(base_url, headers, name)
        if ip:
            node_hosts[name] = ip
            print(f"  {name} → {ip}")
        else:
            # fallback: usar o nome do node diretamente (DNS/hosts)
            node_hosts[name] = name
            print(f"  {name} → {name} (fallback por hostname)")

    print()

    # 3. Habilitar KSM em cada node
    print("[3/3] Habilitando KSM em cada node...\n")
    results = []
    for n in nodes:
        name = n["node"]
        host = node_hosts[name]
        print(f"  ── {name} ({host}) ──")
        r = enable_ksm_on_node(
            host=host,
            user=args.ssh_user,
            node_name=name,
            key=args.ssh_key,
            port=args.ssh_port,
            dry_run=args.dry_run,
        )
        results.append(r)

        for step in r["steps"]:
            icon = "✓" if step["ok"] else "✗"
            msg = f" — {step['msg']}" if step["msg"] else ""
            print(f"    {icon} {step['label']}{msg}")

        if "ksm_state" in r:
            s = r["ksm_state"]
            print(f"    → KSM run={s['run']} | pages_shared={s['pages_shared']} | pages_unshared={s['pages_unshared']}")

        status = "OK" if r["success"] else "FALHOU"
        print(f"    Status: {status}\n")

    # Resumo
    ok_count = sum(1 for r in results if r["success"])
    print("=" * 60)
    print(f"  Resumo: {ok_count}/{len(results)} nodes configurados com sucesso")
    if ok_count < len(results):
        failed = [r["node"] for r in results if not r["success"]]
        print(f"  Falhas: {', '.join(failed)}")
    print()
    print("  Nota: KSM começa a mesclar páginas gradualmente.")
    print("  Monitore com: cat /sys/kernel/mm/ksm/pages_shared")
    print("=" * 60)


if __name__ == "__main__":
    main()
