terraform {
  required_providers {
    vsphere = {
      source  = "hashicorp/vsphere"
      version = ">= 2.6.0"
    }
  }
}

# ---------------------------------------------------------------------------
# Data sources
# ---------------------------------------------------------------------------

data "vsphere_datacenter" "dc" {
  name = var.datacenter
}

data "vsphere_datastore" "ds" {
  name          = var.datastore
  datacenter_id = data.vsphere_datacenter.dc.id
}

data "vsphere_compute_cluster" "cluster" {
  name          = var.cluster
  datacenter_id = data.vsphere_datacenter.dc.id
}

data "vsphere_resource_pool" "pool" {
  name          = "${var.cluster}/Resources"
  datacenter_id = data.vsphere_datacenter.dc.id
}

data "vsphere_network" "network" {
  name          = var.network
  datacenter_id = data.vsphere_datacenter.dc.id
}

data "vsphere_virtual_machine" "template" {
  name          = var.template_name
  datacenter_id = data.vsphere_datacenter.dc.id
}

# ---------------------------------------------------------------------------
# Windows VM cloned from template
# ---------------------------------------------------------------------------

resource "vsphere_virtual_machine" "vm" {
  name             = var.vm_name
  resource_pool_id = data.vsphere_resource_pool.pool.id
  datastore_id     = data.vsphere_datastore.ds.id
  folder           = var.vm_folder

  num_cpus               = var.num_cpus
  memory                 = var.memory_mb
  guest_id               = data.vsphere_virtual_machine.template.guest_id
  firmware               = data.vsphere_virtual_machine.template.firmware
  efi_secure_boot_enabled = var.efi_secure_boot

  # Required when template has vApp properties
  cdrom {
    client_device = true
  }

  network_interface {
    network_id   = data.vsphere_network.network.id
    adapter_type = data.vsphere_virtual_machine.template.network_interface_types[0]
  }

  # OS disk — inherit size from template unless overridden
  disk {
    label            = "disk0"
    size             = var.disk_size_gb > 0 ? var.disk_size_gb : data.vsphere_virtual_machine.template.disks[0].size
    thin_provisioned = data.vsphere_virtual_machine.template.disks[0].thin_provisioned
    eagerly_scrub    = data.vsphere_virtual_machine.template.disks[0].eagerly_scrub
  }

  clone {
    template_uuid = data.vsphere_virtual_machine.template.id

    customize {
      # Windows-specific customization (runs Sysprep)
      windows_options {
        computer_name         = var.vm_name
        workgroup             = var.join_domain ? null : var.workgroup
        join_domain           = var.join_domain ? var.domain_fqdn : null
        domain_admin_user     = var.join_domain ? var.domain_admin_user : null
        domain_admin_password = var.join_domain ? var.domain_admin_password : null
        admin_password        = var.local_admin_password
        time_zone             = var.time_zone
        auto_logon            = false
        run_once_command_list = var.run_once_commands
      }

      network_interface {
        ipv4_address    = var.ipv4_address
        ipv4_netmask    = var.ipv4_netmask
        dns_server_list = var.dns_servers
        dns_domain      = var.dns_domain
      }

      ipv4_gateway = var.ipv4_gateway
    }
  }

  tools_upgrade_policy        = "upgradeAtPowerCycle"
  wait_for_guest_net_timeout  = 10
  wait_for_guest_net_routable = true

  # Ensure VMware Tools is installed in the template before using this
  lifecycle {
    ignore_changes = [
      # Ignore disk size drift after initial provisioning
      disk,
    ]
  }
}
