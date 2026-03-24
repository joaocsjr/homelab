#!/usr/bin/env python3
"""
CoreScale Homelab Environment Assessment Script
Collects inventory and health data from Proxmox, vSphere, Docker, and local network.
Outputs assessment-report.json and assessment-report.txt.

Usage:
    python3 scripts/assess_environment.py [options]

Environment variables (alternative to CLI args):
    PROXMOX_HOST, PROXMOX_USER, PROXMOX_TOKEN
    VCENTER_HOST, VCENTER_USER, VCENTER_PASSWORD
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import warnings
from datetime import datetime
from typing import Any, Dict, List, Optional

# Suppress InsecureRequestWarning for self-signed certs in homelab
try:
    import requests
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    print("WARNING: SSL verification disabled — self-signed certificates in use.", file=sys.stderr)
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False
    print("WARNING: 'requests' library not found. Proxmox/vSphere sections will be skipped.", file=sys.stderr)


# ---------------------------------------------------------------------------
# CLI / ENV argument parsing
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CoreScale Homelab Environment Assessment Script"
    )
    # Proxmox
    parser.add_argument("--proxmox-host", default=os.environ.get("PROXMOX_HOST", "192.168.1.10"),
                        help="Proxmox API host (default: 192.168.1.10)")
    parser.add_argument("--proxmox-user", default=os.environ.get("PROXMOX_USER"),
                        help="Proxmox API user (e.g. root@pam)")
    parser.add_argument("--proxmox-token", default=os.environ.get("PROXMOX_TOKEN"),
                        help="Proxmox API token (format: TokenID=Secret)")
    # vSphere / vCenter
    parser.add_argument("--vcenter-host", default=os.environ.get("VCENTER_HOST", "192.168.1.23"),
                        help="vCenter host (default: 192.168.1.23)")
    parser.add_argument("--vcenter-user", default=os.environ.get("VCENTER_USER"),
                        help="vCenter username")
    parser.add_argument("--vcenter-password", default=os.environ.get("VCENTER_PASSWORD"),
                        help="vCenter password")
    # Docker remote host (SSH)
    parser.add_argument("--docker-host", default=os.environ.get("DOCKER_HOST", "dk01"),
                        help="Docker host to assess via SSH (default: dk01)")
    parser.add_argument("--docker-ssh-user", default=os.environ.get("DOCKER_SSH_USER", "root"),
                        help="SSH user for Docker host (default: root)")
    parser.add_argument("--docker-ssh-key", default=os.environ.get("DOCKER_SSH_KEY"),
                        help="Path to SSH private key for Docker host (optional)")
    parser.add_argument("--docker-ssh-port", default=int(os.environ.get("DOCKER_SSH_PORT", "22")),
                        type=int, help="SSH port for Docker host (default: 22)")
    # Output
    parser.add_argument("--output-json", default="assessment-report.json",
                        help="Path for JSON output (default: assessment-report.json)")
    parser.add_argument("--output-txt", default="assessment-report.txt",
                        help="Path for text output (default: assessment-report.txt)")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Subtask 1.1 — Proxmox assessment
# ---------------------------------------------------------------------------

def proxmox_api_get(base_url: str, path: str, headers: Dict) -> Optional[Any]:
    """GET from Proxmox REST API; returns parsed data or None on error."""
    if not REQUESTS_AVAILABLE:
        return None
    url = f"{base_url}{path}"
    try:
        resp = requests.get(url, headers=headers, verify=False, timeout=10)
        resp.raise_for_status()
        return resp.json().get("data")
    except Exception as exc:
        print(f"  [WARN] Proxmox GET {path} failed: {exc}", file=sys.stderr)
        return None


def _fmt_bytes(b: Optional[int]) -> str:
    if b is None:
        return "N/A"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PiB"


def assess_proxmox(args: argparse.Namespace) -> Dict:
    """Collect full Proxmox inventory: nodes, VMs, LXC, storage, network, hardware."""
    result: Dict = {"status": "skipped", "cluster": {}, "nodes": [], "storage_pools": []}

    if not args.proxmox_user or not args.proxmox_token:
        result["status"] = "skipped"
        result["reason"] = "No Proxmox credentials provided (--proxmox-user / --proxmox-token)"
        return result

    if not REQUESTS_AVAILABLE:
        result["status"] = "error"
        result["reason"] = "requests library not available"
        return result

    base_url = f"https://{args.proxmox_host}:8006/api2/json"
    headers = {"Authorization": f"PVEAPIToken={args.proxmox_user}!{args.proxmox_token}"}

    # ── Cluster status ────────────────────────────────────────────────────
    cluster_status = proxmox_api_get(base_url, "/cluster/status", headers)
    if cluster_status is None:
        result["status"] = "error"
        result["reason"] = f"Cannot reach Proxmox API at {base_url}"
        return result

    for item in cluster_status:
        if item.get("type") == "cluster":
            result["cluster"] = {
                "name": item.get("name"),
                "quorate": bool(item.get("quorate")),
                "nodes": item.get("nodes"),
                "version": item.get("version"),
            }

    # ── Cluster resources (single call — all VMs/LXC/storage) ────────────
    resources = proxmox_api_get(base_url, "/cluster/resources", headers) or []

    # Index resources by node
    node_vms: Dict[str, List] = {}
    node_lxc: Dict[str, List] = {}
    node_storage: Dict[str, List] = {}

    for r in resources:
        rtype = r.get("type")
        node = r.get("node", "")
        if rtype == "qemu":
            node_vms.setdefault(node, []).append({
                "vmid":              r.get("vmid"),
                "name":              r.get("name"),
                "status":            r.get("status"),
                "cpu_usage_pct":     round((r.get("cpu") or 0) * 100, 2),
                "cpus":              r.get("maxcpu"),
                "memory_used_bytes": r.get("mem"),
                "memory_total_bytes":r.get("maxmem"),
                "disk_used_bytes":   r.get("disk"),
                "disk_total_bytes":  r.get("maxdisk"),
                "uptime_seconds":    r.get("uptime"),
                "ha_state":          r.get("hastate"),
                "tags":              r.get("tags", ""),
            })
        elif rtype == "lxc":
            node_lxc.setdefault(node, []).append({
                "vmid":              r.get("vmid"),
                "name":              r.get("name"),
                "status":            r.get("status"),
                "cpu_usage_pct":     round((r.get("cpu") or 0) * 100, 2),
                "cpus":              r.get("maxcpu"),
                "memory_used_bytes": r.get("mem"),
                "memory_total_bytes":r.get("maxmem"),
                "disk_used_bytes":   r.get("disk"),
                "disk_total_bytes":  r.get("maxdisk"),
                "uptime_seconds":    r.get("uptime"),
            })
        elif rtype == "storage":
            node_storage.setdefault(node, []).append({
                "storage":           r.get("storage"),
                "type":              r.get("plugintype"),
                "total_bytes":       r.get("maxdisk"),
                "used_bytes":        r.get("disk"),
                "avail_bytes":       (r.get("maxdisk") or 0) - (r.get("disk") or 0),
                "status":            r.get("status"),
                "shared":            r.get("shared"),
            })

    # ── Per-node detailed data ────────────────────────────────────────────
    nodes_data = proxmox_api_get(base_url, "/nodes", headers) or []
    result["status"] = "ok"
    result["api_url"] = base_url

    for node_info in nodes_data:
        node_name = node_info.get("node", "unknown")
        is_online = node_info.get("status") == "online"

        node_entry: Dict = {
            "name":              node_name,
            "status":            node_info.get("status"),
            "cpu_usage_pct":     round((node_info.get("cpu") or 0) * 100, 2),
            "cpu_cores":         node_info.get("maxcpu"),
            "memory_used_bytes": node_info.get("mem"),
            "memory_total_bytes":node_info.get("maxmem"),
            "disk_used_bytes":   node_info.get("disk"),
            "disk_total_bytes":  node_info.get("maxdisk"),
            "uptime_seconds":    node_info.get("uptime"),
            "vms":               node_vms.get(node_name, []),
            "lxc":               node_lxc.get(node_name, []),
            "storage":           node_storage.get(node_name, []),
            "network":           [],
            "hardware":          {},
        }

        if is_online:
            # Network interfaces
            net_data = proxmox_api_get(base_url, f"/nodes/{node_name}/network", headers) or []
            for iface in net_data:
                node_entry["network"].append({
                    "iface":    iface.get("iface"),
                    "type":     iface.get("type"),
                    "address":  iface.get("address"),
                    "netmask":  iface.get("netmask"),
                    "gateway":  iface.get("gateway"),
                    "bridge_ports": iface.get("bridge_ports"),
                    "bridge_vlan_aware": iface.get("bridge_vlan_aware"),
                    "active":   iface.get("active"),
                    "autostart":iface.get("autostart"),
                })

            # Hardware / CPU info
            node_status = proxmox_api_get(base_url, f"/nodes/{node_name}/status", headers) or {}
            cpu_info = node_status.get("cpuinfo", {})
            node_entry["hardware"] = {
                "cpu_model":   cpu_info.get("model"),
                "cpu_sockets": cpu_info.get("sockets"),
                "cpu_cores":   cpu_info.get("cores"),
                "cpu_threads": cpu_info.get("cpus"),
                "kernel":      node_status.get("kversion"),
                "pve_version": node_status.get("pveversion"),
            }

            # Disks
            disks = proxmox_api_get(base_url, f"/nodes/{node_name}/disks/list", headers) or []
            node_entry["disks"] = []
            for disk in disks:
                node_entry["disks"].append({
                    "devpath":  disk.get("devpath"),
                    "size":     disk.get("size"),
                    "model":    disk.get("model"),
                    "type":     disk.get("type"),
                    "health":   disk.get("health"),
                    "wearout":  disk.get("wearout"),
                    "used":     disk.get("used"),
                })

        # Aggregate storage pools
        for pool in node_entry["storage"]:
            result["storage_pools"].append({**pool, "node": node_name})

        result["nodes"].append(node_entry)

    # ── Summary counts ────────────────────────────────────────────────────
    total_vms = sum(len(n["vms"]) for n in result["nodes"])
    total_lxc = sum(len(n["lxc"]) for n in result["nodes"])
    running_vms = sum(1 for n in result["nodes"] for v in n["vms"] if v["status"] == "running")
    running_lxc = sum(1 for n in result["nodes"] for c in n["lxc"] if c["status"] == "running")
    result["summary"] = {
        "total_nodes":   len(result["nodes"]),
        "online_nodes":  sum(1 for n in result["nodes"] if n["status"] == "online"),
        "total_vms":     total_vms,
        "running_vms":   running_vms,
        "total_lxc":     total_lxc,
        "running_lxc":   running_lxc,
        "storage_pools": len(result["storage_pools"]),
    }

    return result


# ---------------------------------------------------------------------------
# Subtask 1.2 — vSphere / vCenter assessment
# ---------------------------------------------------------------------------

def vsphere_session_auth(vcenter_host: str, user: str, password: str) -> Optional[str]:
    """Authenticate to vCenter REST API and return session token."""
    # Try new API path first (vSphere 7+), fallback to legacy
    for path in ("/api/session", "/rest/com/vmware/cis/session"):
        url = f"https://{vcenter_host}{path}"
        try:
            resp = requests.post(url, auth=(user, password), verify=False, timeout=10)
            if resp.status_code == 201:
                return resp.json()  # new API returns token directly
            if resp.status_code == 200:
                val = resp.json()
                return val.get("value") if isinstance(val, dict) else val
        except Exception as exc:
            print(f"  [WARN] vCenter auth {path} failed: {exc}", file=sys.stderr)
    return None


def vsphere_api_get(vcenter_host: str, path: str, session_token: str) -> Optional[Any]:
    """GET from vSphere REST API — tries new API then legacy."""
    headers = {
        "vmware-api-session-id": session_token,
        "Authorization": f"Bearer {session_token}",
    }
    for base in (f"https://{vcenter_host}/api", f"https://{vcenter_host}/rest"):
        # Adjust path prefix
        api_path = path if base.endswith("/api") else path.replace("/vcenter/", "/vcenter/")
        url = f"{base}{api_path}"
        try:
            resp = requests.get(url, headers=headers, verify=False, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                return data.get("value", data)  # new API has no "value" wrapper
        except Exception:
            pass
    return None


def assess_vsphere(args: argparse.Namespace) -> Dict:
    """Collect full vSphere inventory: hosts, VMs (with CPU/mem), datastores, networks, resource pools."""
    result: Dict = {
        "status": "skipped",
        "hosts": [], "vms": [], "datastores": [],
        "networks": [], "resource_pools": [],
    }

    if not args.vcenter_user or not args.vcenter_password:
        result["status"] = "skipped"
        result["reason"] = "No vCenter credentials provided (--vcenter-user / --vcenter-password)"
        return result

    if not REQUESTS_AVAILABLE:
        result["status"] = "error"
        result["reason"] = "requests library not available"
        return result

    session_token = vsphere_session_auth(args.vcenter_host, args.vcenter_user, args.vcenter_password)
    if not session_token:
        result["status"] = "error"
        result["reason"] = f"Cannot authenticate to vCenter at {args.vcenter_host}"
        return result

    result["status"] = "ok"
    result["vcenter_host"] = args.vcenter_host

    headers = {
        "vmware-api-session-id": session_token,
        "Authorization": f"Bearer {session_token}",
    }

    def _get(path: str) -> Optional[Any]:
        for base in (f"https://{args.vcenter_host}/api",
                     f"https://{args.vcenter_host}/rest"):
            try:
                resp = requests.get(f"{base}{path}", headers=headers, verify=False, timeout=10)
                if resp.status_code == 200:
                    data = resp.json()
                    return data.get("value", data)
            except Exception:
                pass
        return None

    # ESXi hosts
    hosts = _get("/vcenter/host") or []
    for h in hosts:
        result["hosts"].append({
            "host":             h.get("host"),
            "name":             h.get("name"),
            "connection_state": h.get("connection_state"),
            "power_state":      h.get("power_state"),
        })

    # VMs — basic list
    vms = _get("/vcenter/vm") or []
    for vm in vms:
        vm_id = vm.get("vm")
        # Detailed info per VM
        detail = _get(f"/vcenter/vm/{vm_id}") or {}
        cpu = detail.get("cpu", {})
        mem = detail.get("memory", {})
        guest = detail.get("guest_OS", vm.get("guest_OS", ""))
        nics = detail.get("nics", {})
        disks = detail.get("disks", {})

        result["vms"].append({
            "vm":              vm_id,
            "name":            vm.get("name"),
            "power_state":     vm.get("power_state"),
            "cpu_count":       vm.get("cpu_count") or cpu.get("count"),
            "cpu_cores_per_socket": cpu.get("cores_per_socket"),
            "memory_size_mib": vm.get("memory_size_MiB") or mem.get("size_MiB"),
            "guest_os":        guest,
            "nic_count":       len(nics) if isinstance(nics, dict) else 0,
            "disk_count":      len(disks) if isinstance(disks, dict) else 0,
        })

    # Datastores
    datastores = _get("/vcenter/datastore") or []
    for ds in datastores:
        cap = ds.get("capacity", 0) or 0
        free = ds.get("free_space", 0) or 0
        used_pct = round((cap - free) / cap * 100, 1) if cap else 0
        result["datastores"].append({
            "datastore":        ds.get("datastore"),
            "name":             ds.get("name"),
            "type":             ds.get("type"),
            "capacity_bytes":   cap,
            "free_space_bytes": free,
            "used_pct":         used_pct,
        })

    # Networks
    networks = _get("/vcenter/network") or []
    for net in networks:
        result["networks"].append({
            "network": net.get("network"),
            "name":    net.get("name"),
            "type":    net.get("type"),
        })

    # Resource pools
    pools = _get("/vcenter/resource-pool") or []
    for pool in pools:
        result["resource_pools"].append({
            "resource_pool": pool.get("resource_pool"),
            "name":          pool.get("name"),
        })

    # Summary
    result["summary"] = {
        "total_hosts":    len(result["hosts"]),
        "connected_hosts": sum(1 for h in result["hosts"] if h.get("connection_state") == "CONNECTED"),
        "total_vms":      len(result["vms"]),
        "powered_on_vms": sum(1 for v in result["vms"] if v.get("power_state") == "POWERED_ON"),
        "datastores":     len(result["datastores"]),
        "networks":       len(result["networks"]),
    }

    return result


# ---------------------------------------------------------------------------
# Subtask 1.3 — Docker container and Compose stack enumeration
# ---------------------------------------------------------------------------

def run_cmd(cmd: List[str], timeout: int = 15) -> Optional[str]:
    """Run a subprocess command locally and return stdout, or None on failure."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if result.returncode == 0:
            return result.stdout.strip()
        return None
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        print(f"  [WARN] Command {cmd[0]} failed: {exc}", file=sys.stderr)
        return None


def run_ssh_cmd(host: str, user: str, cmd: str,
                port: int = 22, key_path: Optional[str] = None,
                timeout: int = 20) -> Optional[str]:
    """Run a command on a remote host via SSH and return stdout, or None on failure."""
    ssh_cmd = [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=10",
        "-o", "BatchMode=yes",
        "-p", str(port),
    ]
    if key_path:
        ssh_cmd += ["-i", key_path]
    ssh_cmd += [f"{user}@{host}", cmd]

    try:
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=timeout)
        if result.returncode == 0:
            return result.stdout.strip()
        print(f"  [WARN] SSH {host} cmd failed (rc={result.returncode}): {result.stderr[:120]}",
              file=sys.stderr)
        return None
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        print(f"  [WARN] SSH {host} failed: {exc}", file=sys.stderr)
        return None


def _env_keys_only(env_list: List[str]) -> List[str]:
    """Return only the keys from a list of KEY=value strings."""
    keys = []
    for item in env_list:
        if "=" in item:
            keys.append(item.split("=", 1)[0])
        else:
            keys.append(item)
    return keys


def assess_docker(args: argparse.Namespace) -> Dict:
    """Enumerate Docker containers and Compose stacks on remote host dk01 via SSH."""
    host     = args.docker_host
    user     = args.docker_ssh_user
    port     = args.docker_ssh_port
    key_path = args.docker_ssh_key

    result: Dict = {
        "status": "skipped",
        "host": host,
        "containers": [],
        "compose_stacks": [],
    }

    def _ssh(cmd: str, timeout: int = 20) -> Optional[str]:
        return run_ssh_cmd(host, user, cmd, port=port, key_path=key_path, timeout=timeout)

    # ── Connectivity check ────────────────────────────────────────────────
    ping = _ssh("docker info --format '{{.ServerVersion}}'", timeout=15)
    if ping is None:
        result["status"] = "unavailable"
        result["reason"] = (
            f"Cannot reach Docker on {user}@{host}:{port} via SSH. "
            "Ensure SSH key auth is configured and Docker is running."
        )
        return result

    result["status"] = "ok"
    result["docker_version"] = ping

    # ── Containers ───────────────────────────────────────────────────────
    raw = _ssh("docker ps -a --format '{{json .}}'")
    if raw:
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except json.JSONDecodeError:
                continue

            cid = c.get("ID", c.get("Id", ""))

            # Inspect for volumes and env keys
            inspect_raw = _ssh(f"docker inspect {cid}")
            volumes: List[str] = []
            env_keys: List[str] = []
            if inspect_raw:
                try:
                    inspect = json.loads(inspect_raw)
                    if inspect:
                        cfg = inspect[0].get("Config", {})
                        env_keys = _env_keys_only(cfg.get("Env") or [])
                        mounts = inspect[0].get("Mounts", [])
                        volumes = [
                            m.get("Source", "") + ":" + m.get("Destination", "")
                            for m in mounts
                        ]
                except (json.JSONDecodeError, IndexError):
                    pass

            result["containers"].append({
                "id":      cid,
                "name":    c.get("Names", c.get("Name", "")),
                "image":   c.get("Image"),
                "status":  c.get("Status"),
                "ports":   c.get("Ports", ""),
                "volumes": volumes,
                "env_keys": env_keys,
            })

    # ── Compose stacks ───────────────────────────────────────────────────
    compose_raw = _ssh("docker compose ls --format json 2>/dev/null || docker-compose ls --format json 2>/dev/null")
    if compose_raw:
        try:
            stacks = json.loads(compose_raw)
            for stack in stacks:
                stack_name   = stack.get("Name", "")
                config_files = stack.get("ConfigFiles", "")
                services: List[Dict] = []

                # Fetch and parse each compose file remotely
                for cfg_file in config_files.split(","):
                    cfg_file = cfg_file.strip()
                    if not cfg_file:
                        continue
                    file_content = _ssh(f"cat {cfg_file} 2>/dev/null")
                    if file_content:
                        svc_details = _parse_compose_content(file_content, cfg_file)
                        services.extend(svc_details)

                result["compose_stacks"].append({
                    "name":         stack_name,
                    "status":       stack.get("Status", ""),
                    "config_files": config_files,
                    "services":     services,
                })
        except json.JSONDecodeError:
            pass

    result["summary"] = {
        "total_containers": len(result["containers"]),
        "running":  sum(1 for c in result["containers"] if "Up" in (c.get("status") or "")),
        "stopped":  sum(1 for c in result["containers"] if "Exited" in (c.get("status") or "")),
        "compose_stacks": len(result["compose_stacks"]),
    }

    return result


def _parse_compose_file(path: str) -> List[Dict]:
    """Parse a docker-compose YAML file and return service summaries."""
    try:
        with open(path, "r") as f:
            content = f.read()
    except Exception as exc:
        return [{"note": f"Failed to read {path}: {exc}"}]
    return _parse_compose_content(content, path)


def _parse_compose_content(content: str, source: str = "") -> List[Dict]:
    """Parse docker-compose YAML content string and return service summaries."""
    try:
        import yaml
    except ImportError:
        return [{"note": f"yaml library not available; cannot parse {source}"}]

    try:
        data = yaml.safe_load(content)
    except Exception as exc:
        return [{"note": f"Failed to parse {source}: {exc}"}]

    services = []
    for svc_name, svc_cfg in (data.get("services") or {}).items():
        if not isinstance(svc_cfg, dict):
            continue
        env_raw = svc_cfg.get("environment") or []
        if isinstance(env_raw, dict):
            env_keys = list(env_raw.keys())
        else:
            env_keys = _env_keys_only(env_raw)

        volumes_raw = svc_cfg.get("volumes") or []
        volumes = [str(v) for v in volumes_raw]

        ports_raw = svc_cfg.get("ports") or []
        ports = [str(p) for p in ports_raw]

        services.append({
            "name": svc_name,
            "image": svc_cfg.get("image", ""),
            "ports": ports,
            "volumes": volumes,
            "env_keys": env_keys,
            "depends_on": list((svc_cfg.get("depends_on") or {}).keys())
                          if isinstance(svc_cfg.get("depends_on"), dict)
                          else (svc_cfg.get("depends_on") or []),
        })
    return services


# ---------------------------------------------------------------------------
# Subtask 1.4 — HA readiness analysis
# ---------------------------------------------------------------------------

def check_proxmox_quorum(proxmox_data: Dict) -> Dict:
    """Check Proxmox cluster quorum status via pvecm (SSH/local)."""
    check: Dict = {"name": "proxmox_cluster_quorum", "status": "unknown", "detail": ""}

    output = run_cmd(["pvecm", "status"])
    if output is None:
        # Try via SSH to proxmox host if pvecm not local
        check["status"] = "skip"
        check["detail"] = "pvecm not available locally; run on a Proxmox node"
        return check

    if "Quorate: Yes" in output or "quorate" in output.lower():
        check["status"] = "pass"
        check["detail"] = "Proxmox cluster is quorate"
    else:
        check["status"] = "fail"
        check["detail"] = "Proxmox cluster is NOT quorate — check corosync"
    return check


def check_glusterfs_replicas() -> Dict:
    """Check GlusterFS volume replica count."""
    check: Dict = {"name": "glusterfs_replica_count", "status": "unknown", "detail": "", "volumes": []}

    output = run_cmd(["gluster", "volume", "info", "all"])
    if output is None:
        check["status"] = "skip"
        check["detail"] = "gluster CLI not available; run on a GlusterFS node"
        return check

    volumes_found = []
    current_vol: Optional[str] = None
    replica_count = 0
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("Volume Name:"):
            current_vol = line.split(":", 1)[1].strip()
            replica_count = 0
        elif line.startswith("Number of Bricks:") and current_vol:
            # e.g. "Number of Bricks: 1 x 2 = 2"
            parts = line.split(":")
            if len(parts) > 1:
                try:
                    replica_count = int(parts[1].strip().split("x")[1].strip().split("=")[0].strip())
                except (ValueError, IndexError):
                    replica_count = 0
            volumes_found.append({
                "volume": current_vol,
                "replica_count": replica_count,
                "pass": replica_count >= 2,
            })

    check["volumes"] = volumes_found
    if not volumes_found:
        check["status"] = "skip"
        check["detail"] = "No GlusterFS volumes found"
    elif all(v["pass"] for v in volumes_found):
        check["status"] = "pass"
        check["detail"] = f"All {len(volumes_found)} volume(s) have replica count >= 2"
    else:
        check["status"] = "fail"
        check["detail"] = "One or more GlusterFS volumes have replica count < 2"
    return check


def check_k3s_nodes() -> Dict:
    """Check K3s node count and roles."""
    check: Dict = {"name": "k3s_node_count", "status": "unknown", "detail": "", "nodes": []}

    output = run_cmd(["kubectl", "get", "nodes", "-o", "json"])
    if output is None:
        check["status"] = "skip"
        check["detail"] = "kubectl not available or cluster not reachable"
        return check

    try:
        data = json.loads(output)
        items = data.get("items", [])
        nodes = []
        for item in items:
            name = item.get("metadata", {}).get("name", "")
            labels = item.get("metadata", {}).get("labels", {})
            role = "worker"
            if "node-role.kubernetes.io/control-plane" in labels or "node-role.kubernetes.io/master" in labels:
                role = "control-plane"
            conditions = item.get("status", {}).get("conditions", [])
            ready = any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions)
            nodes.append({"name": name, "role": role, "ready": ready})

        check["nodes"] = nodes
        ready_count = sum(1 for n in nodes if n["ready"])
        cp_count = sum(1 for n in nodes if n["role"] == "control-plane")
        worker_count = sum(1 for n in nodes if n["role"] == "worker")

        if len(nodes) == 0:
            check["status"] = "fail"
            check["detail"] = "No K3s nodes found"
        elif ready_count < len(nodes):
            check["status"] = "fail"
            check["detail"] = f"{ready_count}/{len(nodes)} nodes Ready; {cp_count} control-plane, {worker_count} workers"
        else:
            check["status"] = "pass"
            check["detail"] = f"{len(nodes)} nodes Ready: {cp_count} control-plane, {worker_count} workers"
    except json.JSONDecodeError:
        check["status"] = "error"
        check["detail"] = "Failed to parse kubectl output"

    return check


def assess_ha_readiness(proxmox_data: Dict) -> Dict:
    """Run all HA readiness checks and return pass/fail per check."""
    return {
        "status": "ok",
        "checks": [
            check_proxmox_quorum(proxmox_data),
            check_glusterfs_replicas(),
            check_k3s_nodes(),
        ],
    }


# ---------------------------------------------------------------------------
# Subtask 1.5 — Network assessment
# ---------------------------------------------------------------------------

METALB_POOL_START = "192.168.1.200"
METALB_POOL_END = "192.168.1.220"
PIHOLE_HOST = "192.168.1.2"
PIHOLE_DNS_PORT = 53


def _ip_to_int(ip: str) -> int:
    parts = ip.split(".")
    return (int(parts[0]) << 24) | (int(parts[1]) << 16) | (int(parts[2]) << 8) | int(parts[3])


def _int_to_ip(n: int) -> str:
    return f"{(n >> 24) & 0xFF}.{(n >> 16) & 0xFF}.{(n >> 8) & 0xFF}.{n & 0xFF}"


def get_metalb_pool_ips() -> List[str]:
    start = _ip_to_int(METALB_POOL_START)
    end = _ip_to_int(METALB_POOL_END)
    return [_int_to_ip(i) for i in range(start, end + 1)]


def check_ip_in_use(ip: str) -> bool:
    """Ping an IP to check if it's in use (returns True if reachable)."""
    result = subprocess.run(
        ["ping", "-c", "1", "-W", "1", ip],
        capture_output=True, timeout=5
    )
    return result.returncode == 0


def assess_network() -> Dict:
    """Enumerate VLANs/bridges, validate MetalLB pool, check Pi-hole DNS."""
    result: Dict = {
        "status": "ok",
        "bridges": [],
        "vlans": [],
        "metalb_pool": {
            "range": f"{METALB_POOL_START}-{METALB_POOL_END}",
            "conflicts": [],
            "status": "unknown",
        },
        "pihole_dns": {"host": PIHOLE_HOST, "reachable": False, "status": "unknown"},
    }

    # --- Enumerate bridges via `ip link` ---
    ip_output = run_cmd(["ip", "-j", "link", "show"])
    if ip_output:
        try:
            links = json.loads(ip_output)
            for link in links:
                if link.get("link_type") == "ether" or "bridge" in link.get("flags", []):
                    if link.get("linkinfo", {}).get("info_kind") == "bridge" or \
                       link.get("link_type") == "bridge":
                        result["bridges"].append({
                            "name": link.get("ifname"),
                            "state": link.get("operstate"),
                            "flags": link.get("flags", []),
                        })
        except json.JSONDecodeError:
            # Fallback: plain text parsing
            plain = run_cmd(["ip", "link", "show"])
            if plain:
                for line in plain.splitlines():
                    if "BROADCAST" in line and ("vmbr" in line or "br-" in line or "bridge" in line):
                        parts = line.split(":")
                        if len(parts) >= 2:
                            result["bridges"].append({"name": parts[1].strip(), "state": "unknown"})

    # --- VLAN info via `bridge vlan show` ---
    vlan_output = run_cmd(["bridge", "vlan", "show"])
    if vlan_output:
        current_iface = None
        for line in vlan_output.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if parts and not parts[0].isdigit() and parts[0] != "port":
                current_iface = parts[0]
                if len(parts) > 1:
                    result["vlans"].append({"interface": current_iface, "vlan_id": parts[1]})
            elif parts and parts[0].isdigit() and current_iface:
                result["vlans"].append({"interface": current_iface, "vlan_id": parts[0]})

    # --- MetalLB pool conflict check ---
    pool_ips = get_metalb_pool_ips()
    conflicts = []
    print(f"  Checking MetalLB pool {METALB_POOL_START}-{METALB_POOL_END} ({len(pool_ips)} IPs)...", file=sys.stderr)
    for ip in pool_ips:
        if check_ip_in_use(ip):
            conflicts.append(ip)

    result["metalb_pool"]["conflicts"] = conflicts
    if conflicts:
        result["metalb_pool"]["status"] = "conflict"
        result["metalb_pool"]["detail"] = f"{len(conflicts)} IP(s) already in use: {', '.join(conflicts)}"
    else:
        result["metalb_pool"]["status"] = "clear"
        result["metalb_pool"]["detail"] = "All MetalLB pool IPs are available"

    # --- Pi-hole DNS reachability ---
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        conn_result = sock.connect_ex((PIHOLE_HOST, PIHOLE_DNS_PORT))
        sock.close()
        if conn_result == 0:
            result["pihole_dns"]["reachable"] = True
            result["pihole_dns"]["status"] = "pass"
            result["pihole_dns"]["detail"] = f"Pi-hole DNS reachable at {PIHOLE_HOST}:{PIHOLE_DNS_PORT}"
        else:
            result["pihole_dns"]["status"] = "fail"
            result["pihole_dns"]["detail"] = f"Pi-hole DNS not reachable at {PIHOLE_HOST}:{PIHOLE_DNS_PORT}"
    except Exception as exc:
        result["pihole_dns"]["status"] = "error"
        result["pihole_dns"]["detail"] = f"DNS check error: {exc}"

    return result


# ---------------------------------------------------------------------------
# Subtask 1.6 — Migration candidate identification
# ---------------------------------------------------------------------------

# Known base images that are well-understood for Kubernetes migration
KNOWN_BASE_IMAGES = {
    "wordpress", "mysql", "mariadb", "postgres", "postgresql",
    "redis", "nginx", "apache", "httpd", "node", "python",
    "ruby", "php", "golang", "java", "openjdk", "tomcat",
    "mongo", "mongodb", "elasticsearch", "kibana", "grafana",
    "prometheus", "influxdb", "rabbitmq", "kafka", "zookeeper",
    "home-assistant", "homeassistant", "n8n", "nextcloud",
    "gitea", "gitlab", "jenkins", "sonarqube", "vault",
    "traefik", "caddy", "haproxy", "pihole", "portainer",
}


def _image_is_known(image: str) -> bool:
    """Check if the image base name is in the known list."""
    # Strip registry prefix and tag
    name = image.split("/")[-1].split(":")[0].lower()
    # Also check full path base
    full_base = image.split(":")[0].lower()
    return name in KNOWN_BASE_IMAGES or any(k in full_base for k in KNOWN_BASE_IMAGES)


def classify_migration_candidate(item: Dict, source: str = "container") -> Dict:
    """
    Classify a container or Compose service as 'migrate' or 'skip'.
    Criteria:
      - 'migrate' if: has persistent volumes AND image is known
      - 'skip' if: no volumes OR unknown image
    """
    image = item.get("image", "")
    volumes = item.get("volumes", [])
    has_volumes = bool(volumes)
    known_image = _image_is_known(image)

    if has_volumes and known_image:
        classification = "migrate"
        reason = "Has persistent volumes and known base image"
    elif not has_volumes and known_image:
        classification = "skip"
        reason = "No persistent volumes (stateless — can migrate but low priority)"
    elif has_volumes and not known_image:
        classification = "skip"
        reason = "Has volumes but unknown/custom image — manual review required"
    else:
        classification = "skip"
        reason = "No volumes and unknown image"

    return {
        "name": item.get("name", ""),
        "image": image,
        "source": source,
        "has_volumes": has_volumes,
        "known_image": known_image,
        "classification": classification,
        "reason": reason,
    }


def assess_migration_candidates(docker_data: Dict) -> Dict:
    """Identify migration candidates from Docker containers and Compose stacks."""
    result: Dict = {"status": "ok", "candidates": []}

    if docker_data.get("status") not in ("ok",):
        result["status"] = "skipped"
        result["reason"] = "Docker assessment not available"
        return result

    # Standalone containers
    for container in docker_data.get("containers", []):
        candidate = classify_migration_candidate(container, source="docker-container")
        result["candidates"].append(candidate)

    # Compose services
    for stack in docker_data.get("compose_stacks", []):
        for svc in stack.get("services", []):
            svc_with_name = {**svc, "name": f"{stack['name']}/{svc.get('name', '')}"}
            candidate = classify_migration_candidate(svc_with_name, source=f"compose:{stack['name']}")
            result["candidates"].append(candidate)

    migrate_count = sum(1 for c in result["candidates"] if c["classification"] == "migrate")
    skip_count = len(result["candidates"]) - migrate_count
    result["summary"] = {
        "total": len(result["candidates"]),
        "migrate": migrate_count,
        "skip": skip_count,
    }
    return result


# ---------------------------------------------------------------------------
# Subtask 1.7 — Gap analysis, recommendations, and output generation
# ---------------------------------------------------------------------------

def build_recommendations(report: Dict) -> List[str]:
    """Derive gap analysis recommendations from the collected data."""
    recs: List[str] = []

    # Proxmox
    proxmox = report.get("proxmox", {})
    if proxmox.get("status") == "skipped":
        recs.append("GAP: Proxmox credentials not provided — cannot assess virtualization layer.")
    elif proxmox.get("status") == "error":
        recs.append(f"GAP: Proxmox API unreachable — {proxmox.get('reason', '')}.")
    else:
        nodes = proxmox.get("nodes", [])
        if len(nodes) < 2:
            recs.append("GAP: Fewer than 2 Proxmox nodes detected — HA/live migration requires 2 nodes.")
        for node in nodes:
            if node.get("status") != "online":
                recs.append(f"GAP: Proxmox node '{node['name']}' is not online (status: {node.get('status')}).")
        storage_pools = proxmox.get("storage_pools", [])
        zfs_pools = [p for p in storage_pools if p.get("type") in ("zfspool", "zfs")]
        if not zfs_pools:
            recs.append("GAP: No ZFS storage pools found on Proxmox — ZFS is required for local-zfs storage class.")
        # Check nodes with null CPU/mem (token permission issue)
        null_metric_nodes = [n["name"] for n in nodes if n.get("status") == "online"
                             and n.get("cpu_usage_pct") == 0 and n.get("memory_total_bytes") is None]
        if null_metric_nodes:
            recs.append(f"GAP: Nodes {null_metric_nodes} returned null metrics — "
                        "add PVEAuditor role to API token at path '/' in Proxmox UI.")

    # vSphere
    vsphere = report.get("vsphere", {})
    if vsphere.get("status") == "skipped":
        recs.append("INFO: vSphere credentials not provided — vSphere inventory skipped.")
    elif vsphere.get("status") == "error":
        recs.append(f"GAP: vCenter API unreachable — {vsphere.get('reason', '')}.")

    # HA readiness
    ha = report.get("ha_readiness", {})
    for check in ha.get("checks", []):
        if check.get("status") == "fail":
            recs.append(f"GAP: HA check '{check['name']}' FAILED — {check.get('detail', '')}.")
        elif check.get("status") == "skip":
            recs.append(f"INFO: HA check '{check['name']}' skipped — {check.get('detail', '')}.")

    # Network
    network = report.get("network", {})
    metalb = network.get("metalb_pool", {})
    if metalb.get("status") == "conflict":
        recs.append(f"GAP: MetalLB pool conflict — {metalb.get('detail', '')}. Resolve IP conflicts before deploying MetalLB.")
    pihole = network.get("pihole_dns", {})
    if pihole.get("status") == "fail":
        recs.append(f"GAP: Pi-hole DNS not reachable at {PIHOLE_HOST} — split-horizon DNS will not work.")
    if not network.get("bridges"):
        recs.append("INFO: No Linux bridges detected locally — bridge enumeration requires running on a Proxmox node.")

    # Migration
    migration = report.get("migration_candidates", {})
    if migration.get("status") == "skipped":
        recs.append("INFO: Docker not available — migration candidate analysis skipped.")
    else:
        summary = migration.get("summary", {})
        migrate_count = summary.get("migrate", 0)
        if migrate_count > 0:
            recs.append(
                f"ACTION: {migrate_count} container(s)/service(s) identified as migration candidates "
                f"— convert to Kubernetes manifests using kompose."
            )
        candidates = migration.get("candidates", [])
        manual_review = [c for c in candidates if c.get("has_volumes") and not c.get("known_image")]
        if manual_review:
            names = ", ".join(c["name"] for c in manual_review)
            recs.append(f"ACTION: Manual review required for containers with unknown images: {names}.")

    # Docker
    docker = report.get("docker", {})
    if docker.get("status") == "ok":
        containers = docker.get("containers", [])
        if containers:
            recs.append(
                f"INFO: {len(containers)} Docker container(s) found — "
                "review migration candidates section for Kubernetes migration plan."
            )

    if not recs:
        recs.append("No critical gaps detected. Proceed with IaC setup.")

    return recs


def write_json_report(report: Dict, path: str) -> None:
    with open(path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"  JSON report written to: {path}")


def _section_header(title: str) -> str:
    line = "=" * 60
    return f"\n{line}\n  {title}\n{line}\n"


def _check_icon(status: str) -> str:
    return {"pass": "✓", "fail": "✗", "skip": "~", "ok": "✓", "error": "✗"}.get(status, "?")


def write_txt_report(report: Dict, path: str) -> None:
    lines: List[str] = []
    ts = report.get("generated_at", "")
    lines.append("CoreScale Homelab Environment Assessment Report")
    lines.append(f"Generated: {ts}")
    lines.append("")

    # ── Proxmox ──────────────────────────────────────────────────────────
    lines.append(_section_header("PROXMOX CLUSTER"))
    proxmox = report.get("proxmox", {})
    status = proxmox.get("status", "unknown")
    lines.append(f"Status: {status.upper()}")
    if status == "skipped":
        lines.append(f"  Reason: {proxmox.get('reason', '')}")
    elif status == "ok":
        cluster = proxmox.get("cluster", {})
        if cluster:
            quorum = "YES" if cluster.get("quorate") else "NO"
            lines.append(f"  Cluster: {cluster.get('name')}  Quorum: {quorum}  Nodes: {cluster.get('nodes')}")
        s = proxmox.get("summary", {})
        lines.append(f"  Nodes: {s.get('online_nodes')}/{s.get('total_nodes')} online  "
                     f"VMs: {s.get('running_vms')}/{s.get('total_vms')} running  "
                     f"LXC: {s.get('running_lxc')}/{s.get('total_lxc')} running")
        lines.append("")

        for node in proxmox.get("nodes", []):
            mem_used = node.get("memory_used_bytes") or 0
            mem_total = node.get("memory_total_bytes") or 1
            mem_pct = round(mem_used / mem_total * 100, 1) if mem_total else 0
            cpu_pct = round((node.get("cpu_usage_pct") or 0), 1)
            hw = node.get("hardware", {})
            lines.append(f"  ┌─ Node: {node['name']} [{node.get('status', '?')}]")
            lines.append(f"  │  CPU: {cpu_pct}% ({node.get('cpu_cores')} cores)  "
                         f"RAM: {mem_pct}% ({_fmt_bytes(mem_used)} / {_fmt_bytes(mem_total)})")
            if hw.get("cpu_model"):
                lines.append(f"  │  Hardware: {hw.get('cpu_model')}  "
                             f"Sockets: {hw.get('cpu_sockets')}  Threads: {hw.get('cpu_threads')}")
            if hw.get("pve_version"):
                lines.append(f"  │  PVE: {hw.get('pve_version')}  Kernel: {hw.get('kernel')}")

            # Disks
            disks = node.get("disks", [])
            if disks:
                lines.append(f"  │  Disks ({len(disks)}):")
                for d in disks:
                    size_gb = round((d.get("size") or 0) / 1024**3, 0)
                    health = d.get("health", "?")
                    lines.append(f"  │    - {d.get('devpath')} {d.get('model', '')} "
                                 f"{size_gb:.0f}GB [{d.get('type','')}] health={health}")

            # Network interfaces
            net = node.get("network", [])
            if net:
                lines.append(f"  │  Network interfaces ({len(net)}):")
                for iface in net:
                    addr = iface.get("address", "")
                    bridge_ports = iface.get("bridge_ports", "")
                    extra = f" → {bridge_ports}" if bridge_ports else ""
                    lines.append(f"  │    - {iface.get('iface')} [{iface.get('type')}] "
                                 f"{addr}{extra}")

            # Storage
            storage = node.get("storage", [])
            if storage:
                lines.append(f"  │  Storage ({len(storage)}):")
                for pool in storage:
                    avail = _fmt_bytes(pool.get("avail_bytes"))
                    total = _fmt_bytes(pool.get("total_bytes"))
                    lines.append(f"  │    - {pool.get('storage')} [{pool.get('type')}] "
                                 f"avail={avail} / {total}  status={pool.get('status')}")

            # VMs
            vms = node.get("vms", [])
            if vms:
                lines.append(f"  │  VMs ({len(vms)}):")
                for vm in vms:
                    cpu = f"{vm.get('cpu_usage_pct', 0):.1f}%"
                    mem = _fmt_bytes(vm.get("memory_used_bytes"))
                    lines.append(f"  │    - [{vm.get('vmid')}] {vm.get('name')} "
                                 f"[{vm.get('status')}] cpu={cpu} mem={mem}")

            # LXC
            lxc = node.get("lxc", [])
            if lxc:
                lines.append(f"  │  LXC Containers ({len(lxc)}):")
                for ct in lxc:
                    cpu = f"{ct.get('cpu_usage_pct', 0):.1f}%"
                    mem = _fmt_bytes(ct.get("memory_used_bytes"))
                    lines.append(f"  │    - [{ct.get('vmid')}] {ct.get('name')} "
                                 f"[{ct.get('status')}] cpu={cpu} mem={mem}")
            lines.append("  └─")
            lines.append("")

    # ── vSphere ──────────────────────────────────────────────────────────
    lines.append(_section_header("VSPHERE / VCENTER"))
    vsphere = report.get("vsphere", {})
    vstatus = vsphere.get("status", "unknown")
    lines.append(f"Status: {vstatus.upper()}")
    if vstatus == "skipped":
        lines.append(f"  Reason: {vsphere.get('reason', '')}")
    elif vstatus == "ok":
        s = vsphere.get("summary", {})
        lines.append(f"  Hosts: {s.get('connected_hosts')}/{s.get('total_hosts')} connected  "
                     f"VMs: {s.get('powered_on_vms')}/{s.get('total_vms')} powered on  "
                     f"Datastores: {s.get('datastores')}  Networks: {s.get('networks')}")
        lines.append("")

        lines.append("  ESXi Hosts:")
        for h in vsphere.get("hosts", []):
            lines.append(f"    - {h.get('name')} [{h.get('connection_state')}] power={h.get('power_state')}")

        lines.append("\n  Virtual Machines:")
        for vm in vsphere.get("vms", []):
            mem_gib = round((vm.get("memory_size_mib") or 0) / 1024, 1)
            lines.append(f"    - [{vm.get('vm')}] {vm.get('name')} [{vm.get('power_state')}] "
                         f"cpu={vm.get('cpu_count')} mem={mem_gib}GiB os={vm.get('guest_os','?')}")

        lines.append("\n  Datastores:")
        for ds in vsphere.get("datastores", []):
            free = _fmt_bytes(ds.get("free_space_bytes"))
            cap = _fmt_bytes(ds.get("capacity_bytes"))
            used_pct = ds.get("used_pct", 0)
            lines.append(f"    - {ds.get('name')} [{ds.get('type')}] "
                         f"free={free} / {cap} ({used_pct}% used)")

        lines.append("\n  Networks:")
        for net in vsphere.get("networks", []):
            lines.append(f"    - {net.get('name')} [{net.get('type')}]")

        lines.append("\n  Resource Pools:")
        for pool in vsphere.get("resource_pools", []):
            lines.append(f"    - {pool.get('name')}")

    # ── Docker ───────────────────────────────────────────────────────────
    lines.append(_section_header("DOCKER"))
    docker = report.get("docker", {})
    dstatus = docker.get("status", "unknown")
    lines.append(f"Status: {dstatus.upper()}")
    if dstatus == "ok":
        lines.append(f"  Containers: {len(docker.get('containers', []))}")
        for c in docker.get("containers", []):
            lines.append(f"    - {c.get('name')} [{c.get('status')}] image={c.get('image')}")
        lines.append(f"  Compose Stacks: {len(docker.get('compose_stacks', []))}")
        for stack in docker.get("compose_stacks", []):
            lines.append(f"    Stack: {stack.get('name')} [{stack.get('status')}]")
            for svc in stack.get("services", []):
                lines.append(f"      - {svc.get('name')} image={svc.get('image')} "
                             f"volumes={len(svc.get('volumes', []))}")

    # ── HA Readiness ─────────────────────────────────────────────────────
    lines.append(_section_header("HA READINESS"))
    ha = report.get("ha_readiness", {})
    for check in ha.get("checks", []):
        icon = _check_icon(check.get("status", "?"))
        lines.append(f"  [{icon}] {check['name']}: {check.get('detail', check.get('status', ''))}")

    # ── Network ──────────────────────────────────────────────────────────
    lines.append(_section_header("NETWORK ASSESSMENT"))
    network = report.get("network", {})
    lines.append(f"  Bridges detected: {len(network.get('bridges', []))}")
    for br in network.get("bridges", []):
        lines.append(f"    - {br.get('name')} [{br.get('state')}]")
    lines.append(f"  VLANs detected: {len(network.get('vlans', []))}")
    metalb = network.get("metalb_pool", {})
    icon = _check_icon(metalb.get("status", "?"))
    lines.append(f"  [{icon}] MetalLB pool ({metalb.get('range')}): {metalb.get('detail', metalb.get('status'))}")
    pihole = network.get("pihole_dns", {})
    icon = _check_icon(pihole.get("status", "?"))
    lines.append(f"  [{icon}] Pi-hole DNS ({pihole.get('host')}): {pihole.get('detail', pihole.get('status'))}")

    # ── Migration Candidates ─────────────────────────────────────────────
    lines.append(_section_header("MIGRATION CANDIDATES"))
    migration = report.get("migration_candidates", {})
    if migration.get("status") == "skipped":
        lines.append(f"  Skipped: {migration.get('reason', '')}")
    else:
        summary = migration.get("summary", {})
        lines.append(f"  Total: {summary.get('total', 0)}  "
                     f"Migrate: {summary.get('migrate', 0)}  Skip: {summary.get('skip', 0)}")
        for c in migration.get("candidates", []):
            icon = "→" if c["classification"] == "migrate" else "✗"
            lines.append(f"  [{icon}] {c['name']} ({c['image']}) — {c['reason']}")

    # ── Recommendations ──────────────────────────────────────────────────
    lines.append(_section_header("RECOMMENDATIONS & GAP ANALYSIS"))
    for rec in report.get("recommendations", []):
        lines.append(f"  • {rec}")

    lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines))
    print(f"  Text report written to: {path}")


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    args = parse_args()

    print("=== CoreScale Homelab Environment Assessment ===")
    print(f"Started: {datetime.utcnow().isoformat()}Z\n")

    report: Dict = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "schema_version": "1.0",
    }

    # 1.1 Proxmox
    print("[1/6] Assessing Proxmox cluster...")
    report["proxmox"] = assess_proxmox(args)
    px = report["proxmox"]
    if px["status"] == "ok":
        s = px.get("summary", {})
        print(f"      Status: ok — {s.get('online_nodes')}/{s.get('total_nodes')} nodes online, "
              f"{s.get('running_vms')} VMs running, {s.get('running_lxc')} LXC running")
    else:
        print(f"      Status: {px['status']} — {px.get('reason', '')}")

    # 1.2 vSphere
    print("[2/6] Assessing vSphere / vCenter...")
    report["vsphere"] = assess_vsphere(args)
    vs = report["vsphere"]
    if vs["status"] == "ok":
        s = vs.get("summary", {})
        print(f"      Status: ok — {s.get('connected_hosts')} hosts, "
              f"{s.get('powered_on_vms')}/{s.get('total_vms')} VMs on, "
              f"{s.get('datastores')} datastores, {s.get('networks')} networks")
    else:
        print(f"      Status: {vs['status']} — {vs.get('reason', '')}")

    # 1.3 Docker
    print("[3/6] Enumerating Docker containers and Compose stacks...")
    print(f"      Target: {args.docker_ssh_user}@{args.docker_host}:{args.docker_ssh_port} (SSH)")
    report["docker"] = assess_docker(args)
    dk = report["docker"]
    if dk["status"] == "ok":
        s = dk.get("summary", {})
        print(f"      Status: ok — {s.get('total_containers')} containers "
              f"({s.get('running')} running), {s.get('compose_stacks')} compose stacks "
              f"| Docker {dk.get('docker_version', '')}")
    else:
        print(f"      Status: {dk['status']} — {dk.get('reason', '')}")

    # 1.4 HA Readiness
    print("[4/6] Checking HA readiness...")
    report["ha_readiness"] = assess_ha_readiness(report["proxmox"])
    for check in report["ha_readiness"]["checks"]:
        print(f"      {check['name']}: {check['status']}")

    # 1.5 Network
    print("[5/6] Assessing network...")
    report["network"] = assess_network()
    print(f"      MetalLB pool: {report['network']['metalb_pool']['status']}")
    print(f"      Pi-hole DNS:  {report['network']['pihole_dns']['status']}")

    # 1.6 Migration candidates
    print("[6/6] Identifying migration candidates...")
    report["migration_candidates"] = assess_migration_candidates(report["docker"])
    if report["migration_candidates"].get("summary"):
        s = report["migration_candidates"]["summary"]
        print(f"      Total: {s['total']}  Migrate: {s['migrate']}  Skip: {s['skip']}")

    # 1.7 Recommendations + output
    print("\nBuilding recommendations and writing reports...")
    report["recommendations"] = build_recommendations(report)

    write_json_report(report, args.output_json)
    write_txt_report(report, args.output_txt)

    print("\n=== Assessment complete ===")
    print(f"  JSON: {args.output_json}")
    print(f"  Text: {args.output_txt}")

    # Print top recommendations to stdout
    print("\nTop recommendations:")
    for rec in report["recommendations"][:10]:
        print(f"  • {rec}")


if __name__ == "__main__":
    main()
