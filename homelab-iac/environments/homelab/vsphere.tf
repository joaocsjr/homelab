terraform {
  required_version = ">= 1.6.0"

  required_providers {
    vsphere = {
      source  = "hashicorp/vsphere"
      version = ">= 2.6.0"
    }
  }

  backend "local" {
    path = "terraform.tfstate"
  }
}

provider "vsphere" {
  vsphere_server       = var.vcenter_host
  user                 = var.vcenter_user
  password             = var.vcenter_password
  allow_unverified_ssl = var.vcenter_insecure_ssl
}

# ---------------------------------------------------------------------------
# VMs cloned from the existing Ubuntu 24.04 template
# ---------------------------------------------------------------------------

module "kube1" {
  source = "../../modules/vsphere-vm"

  datacenter    = var.vsphere_datacenter
  datastore     = var.vsphere_datastore
  cluster       = var.vsphere_cluster
  network       = var.vsphere_network
  template_name = var.ubuntu_template_name
  vm_folder     = var.vsphere_vm_folder

  vm_name      = "kube1"
  num_cpus     = 4
  memory_mb    = 8196
  disk_size_gb = 200
  ipv4_address = "192.168.15.241"
  ipv4_gateway = var.ipv4_gateway
  dns_servers  = var.dns_servers
  domain       = var.domain

  ssh_public_key = var.ssh_public_key
  admin_username = var.admin_username

  data_disk_size_gb   = 100
  data_disk_datastore = "ssd-02"
}

module "kube2" {
  source = "../../modules/vsphere-vm"

  datacenter    = var.vsphere_datacenter
  datastore     = var.vsphere_datastore
  cluster       = var.vsphere_cluster
  network       = var.vsphere_network
  template_name = var.ubuntu_template_name
  vm_folder     = var.vsphere_vm_folder

  vm_name      = "kube2"
  num_cpus     = 4
  memory_mb    = 8192
  disk_size_gb = 100
  ipv4_address = "192.168.15.242"
  ipv4_gateway = var.ipv4_gateway
  dns_servers  = var.dns_servers
  domain       = var.domain

  ssh_public_key = var.ssh_public_key
  admin_username = var.admin_username

  data_disk_size_gb   = 100
  data_disk_datastore = "ssd-02"
}

module "kube3" {
  source = "../../modules/vsphere-vm"

  datacenter    = var.vsphere_datacenter
  datastore     = var.vsphere_datastore
  cluster       = var.vsphere_cluster
  network       = var.vsphere_network
  template_name = var.ubuntu_template_name
  vm_folder     = var.vsphere_vm_folder

  vm_name      = "kube3"
  num_cpus     = 4
  memory_mb    = 8192
  disk_size_gb = 100
  ipv4_address = "192.168.15.243"
  ipv4_gateway = var.ipv4_gateway
  dns_servers  = var.dns_servers
  domain       = var.domain

  ssh_public_key = var.ssh_public_key
  admin_username = var.admin_username

  data_disk_size_gb   = 100
  data_disk_datastore = "ssd-02"
}
