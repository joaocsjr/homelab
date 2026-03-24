variable "datacenter" {
  description = "vSphere datacenter name"
  type        = string
}

variable "datastore" {
  description = "Datastore where the VM disk will be placed"
  type        = string
}

variable "cluster" {
  description = "vSphere compute cluster name"
  type        = string
}

variable "network" {
  description = "Port group / network name for the VM NIC"
  type        = string
}

variable "template_name" {
  description = "Name of the existing Ubuntu template to clone from"
  type        = string
}

variable "vm_name" {
  description = "Name of the VM to create"
  type        = string
}

variable "vm_folder" {
  description = "vSphere folder path where the VM will be placed"
  type        = string
  default     = "homelab-vms"
}

variable "num_cpus" {
  description = "Number of vCPUs"
  type        = number
  default     = 2
}

variable "memory_mb" {
  description = "Memory in MB"
  type        = number
  default     = 4096
}

variable "disk_size_gb" {
  description = "OS disk size in GB. Set to 0 to inherit from template."
  type        = number
  default     = 0
}

variable "ipv4_address" {
  description = "Static IPv4 address for the VM (192.168.15.x)"
  type        = string
}

variable "ipv4_netmask" {
  description = "IPv4 subnet mask prefix length"
  type        = number
  default     = 24
}

variable "ipv4_gateway" {
  description = "Default gateway"
  type        = string
  default     = "192.168.15.1"
}

variable "dns_servers" {
  description = "List of DNS servers"
  type        = list(string)
  default     = ["192.168.15.2", "8.8.8.8"]
}

variable "domain" {
  description = "DNS domain / search suffix"
  type        = string
  default     = "homelab.local"
}

variable "ssh_public_key" {
  description = "SSH public key injected into the VM via cloud-init"
  type        = string
  sensitive   = true
}

variable "admin_username" {
  description = "Admin username created by cloud-init"
  type        = string
  default     = "ubuntu"
}

variable "data_disk_size_gb" {
  description = "Size of optional second data disk in GB. Set to 0 to skip."
  type        = number
  default     = 0
}

variable "data_disk_datastore" {
  description = "Datastore for the second data disk. Required when data_disk_size_gb > 0."
  type        = string
  default     = ""

  validation {
    condition     = var.data_disk_size_gb == 0 || var.data_disk_datastore != ""
    error_message = "data_disk_datastore must be set when data_disk_size_gb > 0."
  }
}
