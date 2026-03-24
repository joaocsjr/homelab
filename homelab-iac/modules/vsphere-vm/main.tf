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

locals {
  add_data_disk = var.data_disk_size_gb > 0
}

data "vsphere_datastore" "data_ds" {
  count         = local.add_data_disk ? 1 : 0
  name          = var.data_disk_datastore
  datacenter_id = data.vsphere_datacenter.dc.id
}

# ---------------------------------------------------------------------------
# VM cloned from template
# ---------------------------------------------------------------------------

resource "vsphere_virtual_machine" "vm" {
  name             = var.vm_name
  resource_pool_id = data.vsphere_resource_pool.pool.id
  datastore_id     = data.vsphere_datastore.ds.id
  folder           = var.vm_folder

  num_cpus  = var.num_cpus
  memory    = var.memory_mb
  guest_id  = data.vsphere_virtual_machine.template.guest_id

  network_interface {
    network_id   = data.vsphere_network.network.id
    adapter_type = data.vsphere_virtual_machine.template.network_interface_types[0]
  }

  disk {
    label            = "disk0"
    size             = var.disk_size_gb > 0 ? var.disk_size_gb : data.vsphere_virtual_machine.template.disks[0].size
    thin_provisioned = data.vsphere_virtual_machine.template.disks[0].thin_provisioned
    eagerly_scrub    = data.vsphere_virtual_machine.template.disks[0].eagerly_scrub
  }

  dynamic "disk" {
    for_each = local.add_data_disk ? [1] : []
    content {
      label            = "disk1"
      size             = var.data_disk_size_gb
      unit_number      = 1
      controller_type  = "scsi"
      datastore_id     = data.vsphere_datastore.data_ds[0].id
      thin_provisioned = true
      eagerly_scrub    = false
    }
  }

  clone {
    template_uuid = data.vsphere_virtual_machine.template.id

    customize {
      linux_options {
        host_name = var.vm_name
        domain    = var.domain
      }

      network_interface {
        ipv4_address = var.ipv4_address
        ipv4_netmask = var.ipv4_netmask
      }

      ipv4_gateway    = var.ipv4_gateway
      dns_server_list = var.dns_servers
      dns_suffix_list = [var.domain]
    }
  }

  # Required when the template has vApp properties configured —
  # the provider needs a CD-ROM device to deliver them.
  cdrom {
    client_device = true
  }

  # cloud-init via guestinfo (VMware datasource)
  extra_config = {
    "guestinfo.metadata"          = base64encode(templatefile("${path.module}/templates/metadata.yaml.tpl", {
      hostname   = var.vm_name
      ip_address = var.ipv4_address
      netmask    = var.ipv4_netmask
      gateway    = var.ipv4_gateway
      dns        = var.dns_servers[0]
    }))
    "guestinfo.metadata.encoding" = "base64"
    "guestinfo.userdata"          = base64encode(templatefile("${path.module}/templates/userdata.yaml.tpl", {
      ssh_public_key = var.ssh_public_key
      username       = var.admin_username
    }))
    "guestinfo.userdata.encoding" = "base64"
  }

  tools_upgrade_policy        = "upgradeAtPowerCycle"
  wait_for_guest_net_timeout  = 5
  wait_for_guest_net_routable = true
}
