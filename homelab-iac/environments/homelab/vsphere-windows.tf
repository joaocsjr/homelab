# ---------------------------------------------------------------------------
# Windows Server VMs cloned from an existing Windows Server template
#
# Credentials via env vars — never hardcode:
#   export TF_VAR_windows_admin_password="..."
#   export TF_VAR_domain_admin_password="..."   # only if join_domain = true
# ---------------------------------------------------------------------------

module "win-srv01" {
  source = "../../modules/vsphere-vm-windows"

  datacenter    = var.vsphere_datacenter
  datastore     = "local-esxi03"
  cluster       = var.vsphere_cluster
  network       = var.vsphere_network
  template_name = var.windows_template_name
  vm_folder     = var.vsphere_vm_folder

  vm_name      = "win-srv01"
  num_cpus     = 4
  memory_mb    = 8192
  disk_size_gb = 200

  ipv4_address = "192.168.15.60"
  ipv4_gateway = var.ipv4_gateway
  dns_servers  = var.dns_servers
  dns_domain   = var.domain

  local_admin_password = var.windows_admin_password
  time_zone            = var.windows_time_zone

  join_domain           = var.join_domain
  domain_fqdn           = var.domain_fqdn
  domain_admin_user     = var.domain_admin_user
  domain_admin_password = var.domain_admin_password
}

module "win-srv02" {
  source = "../../modules/vsphere-vm-windows"

  datacenter    = var.vsphere_datacenter
  datastore     = "ssd-03"
  cluster       = var.vsphere_cluster
  network       = var.vsphere_network
  template_name = var.windows_template_name
  vm_folder     = var.vsphere_vm_folder

  vm_name      = "win-srv02"
  num_cpus     = 4
  memory_mb    = 8192
  disk_size_gb = 200

  ipv4_address = "192.168.15.61"
  ipv4_gateway = var.ipv4_gateway
  dns_servers  = var.dns_servers
  dns_domain   = var.domain

  local_admin_password = var.windows_admin_password
  time_zone            = var.windows_time_zone

  join_domain           = var.join_domain
  domain_fqdn           = var.domain_fqdn
  domain_admin_user     = var.domain_admin_user
  domain_admin_password = var.domain_admin_password
}
