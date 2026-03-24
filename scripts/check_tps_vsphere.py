#!/usr/bin/env python3
"""
check_tps_vsphere.py - Valida o estado do TPS em todos os hosts ESXi via vCenter API.

Uso:
  python3 scripts/check_tps_vsphere.py \
    --vcenter-host vcsa \
    --vcenter-user administrator@vsphere.local \
    --vcenter-password "senha"

Requer: pip install requests
"""

import argparse
import json
import sys
from typing import Optional, Any

try:
    import requests
    requests.packages.urllib3.disable_warnings()
except ImportError:
    print("ERRO: instale requests: pip install requests")
    sys.exit(1)


def vsphere_login(host: str, user: str, password: str) -> Optional[str]:
    for path in ("/api/session", "/rest/com/vmware/cis/session"):
        url = "https://{}/{}".format(host, path.lstrip("/"))
        try:
            resp = requests.post(url, auth=(user, password), verify=False, timeout=10)
            if resp.status_code in (200, 201):
                val = resp.json()
                return val.get("value") if isinstance(val, dict) else val
        except Exception:
            pass
    return None


def _get(host: str, token: str, path: str) -> Optional[Any]:
    headers = {"vmware-api-session-id": token}
    for base in ("https://{}/api".format(host), "https://{}/rest".format(host)):
        try:
            resp = requests.get(base + path, headers=headers, verify=False, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                return data.get("value", data)
        except Exception:
            pass
    return None


def get_host_advanced_config(host: str, token: str, host_id: str) -> dict:
    """Lê configurações avançadas do host."""
    data = _get(host, token, "/vcenter/host/{}/config/advanced-configuration".format(host_id))
    if isinstance(data, dict):
        return data
    return {}


def get_host_memory_stats(host: str, token: str, host_id: str) -> dict:
    """Lê estatísticas de memória do host."""
    data = _get(host, token, "/vcenter/host/{}/stats".format(host_id))
    if isinstance(data, dict):
        return data
    return {}


def parse_args():
    p = argparse.ArgumentParser(description="Valida estado do TPS nos hosts ESXi")
    p.add_argument("--vcenter-host", default="vcsa")
    p.add_argument("--vcenter-user", default="administrator@vsphere.local")
    p.add_argument("--vcenter-password", required=True)
    return p.parse_args()


def main():
    args = parse_args()

    print("=" * 62)
    print("  VMware vSphere -- TPS Status Check")
    print("=" * 62)

    token = vsphere_login(args.vcenter_host, args.vcenter_user, args.vcenter_password)
    if not token:
        print("ERRO: falha na autenticacao.")
        sys.exit(1)
    print("  Autenticado em https://{}".format(args.vcenter_host))

    hosts = _get(args.vcenter_host, token, "/vcenter/host") or []
    hosts = [h for h in hosts if h.get("connection_state") == "CONNECTED"]

    if not hosts:
        print("  Nenhum host conectado encontrado.")
        sys.exit(0)

    print()

    TPS_KEYS = [
        "Mem.ShareForceSalting",
        "Mem.PSHareEnable",
        "Mem.ShareScanTime",
        "Mem.ShareScanGHz",
    ]

    all_ok = True

    for h in hosts:
        host_id = h.get("host", "")
        host_name = h.get("name", host_id)
        print("  Host: {} ({})".format(host_name, host_id))

        config = get_host_advanced_config(args.vcenter_host, token, host_id)

        if not config:
            print("    [!] Nao foi possivel ler configuracoes avancadas")
            print("        Alternativa: acesse o host via SSH e execute:")
            print("        esxcli system settings advanced list -o /Mem/ShareForceSalting")
            all_ok = False
        else:
            for key in TPS_KEYS:
                val = config.get(key, "N/A")
                # Avaliar se o valor esta correto
                if key == "Mem.ShareForceSalting":
                    ok = str(val) in ("0", "1")
                    status = "OK (inter-VM)" if str(val) == "0" else \
                             "OK (intra-VM)" if str(val) == "1" else \
                             "DESABILITADO" if str(val) == "2" else "N/A"
                elif key == "Mem.PSHareEnable":
                    ok = str(val) == "1"
                    status = "OK (ativo)" if ok else "INATIVO"
                else:
                    ok = val != "N/A"
                    status = str(val)

                icon = "v" if ok else "x"
                print("    [{}] {} = {} ({})".format(icon, key, val, status))
                if not ok:
                    all_ok = False

        print()

    # Instrucoes de validacao manual
    print("-" * 62)
    print("  Validacao manual via SSH no host ESXi:")
    print()
    print("  # Verificar parametros TPS:")
    print("  esxcli system settings advanced list -o /Mem/ShareForceSalting")
    print("  esxcli system settings advanced list -o /Mem/PSHareEnable")
    print()
    print("  # Ver paginas compartilhadas (aumenta gradualmente):")
    print("  esxcli system stats memory get")
    print("  vsish -e get /memory/comprehensive/memStats | grep -i shar")
    print()
    print("  # Via vCenter UI:")
    print("  Host -> Monitor -> Memory -> Shared Memory")
    print("-" * 62)
    print()

    if all_ok:
        print("  Resultado: TPS habilitado em todos os hosts")
    else:
        print("  Resultado: um ou mais hosts com TPS nao configurado")
        print("  Execute: python3 scripts/enable_tps_vsphere.py --vcenter-password <senha>")

    print("=" * 62)


if __name__ == "__main__":
    main()
