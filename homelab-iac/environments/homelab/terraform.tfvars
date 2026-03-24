# ---------------------------------------------------------------------------
# vCenter — credenciais via env vars (não commitar senhas)
#   export TF_VAR_vcenter_user="administrator@vsphere.local"
#   export TF_VAR_vcenter_password="sua-senha"
#   export TF_VAR_ssh_public_key="ssh-ed25519 AAAA..."
# ---------------------------------------------------------------------------

vcenter_host         = "vcsa.cacttus.us"
vcenter_insecure_ssl = true

# ---------------------------------------------------------------------------
# vSphere — ajuste para os nomes reais do seu inventário
# ---------------------------------------------------------------------------

vsphere_datacenter   = "cacttus-dc"
vsphere_datastore    = "local-esxi02"
vsphere_cluster      = "cls-prod"
vsphere_network      = "DSwitch-VMs"
vsphere_vm_folder    = "deploy"

# Nome exato do template Ubuntu 24.04 existente no vCenter
ubuntu_template_name = "ubuntu"

# ---------------------------------------------------------------------------
# Rede 192.168.15.x/24
# ---------------------------------------------------------------------------

ipv4_gateway = "192.168.15.1"
dns_servers  = ["192.168.15.2", "8.8.8.8"]
domain       = "cacttus.us"

# ---------------------------------------------------------------------------
# Acesso SSH
# ---------------------------------------------------------------------------

#admin_username = "ubuntu"
# ssh_public_key — passe via env var: export TF_VAR_ssh_public_key="..."

# ---------------------------------------------------------------------------
# Windows VMs
# ---------------------------------------------------------------------------

windows_template_name = "w2025"
windows_time_zone     = 235   # E. South America Standard Time (UTC-3)

# windows_admin_password — passe via env var:
#   export TF_VAR_windows_admin_password="..."

# Domain join — desabilitado por padrão
join_domain           = false
domain_fqdn           = ""
# domain_admin_user / domain_admin_password — via env vars se necessário
