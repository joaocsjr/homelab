# ---------------------------------------------------------------------------
# vCenter connection
# ---------------------------------------------------------------------------

variable "vcenter_host" {
  description = "vCenter Server hostname or IP"
  type        = string
}

variable "vcenter_user" {
  description = "vCenter administrator username"
  type        = string
  sensitive   = true
}

variable "vcenter_password" {
  description = "vCenter administrator password"
  type        = string
  sensitive   = true
}

variable "vcenter_insecure_ssl" {
  description = "Allow self-signed SSL on vCenter"
  type        = bool
  default     = true
}

# ---------------------------------------------------------------------------
# vSphere placement
# ---------------------------------------------------------------------------

variable "vsphere_datacenter" {
  description = "vSphere datacenter name"
  type        = string
}

variable "vsphere_datastore" {
  description = "Datastore for VM disks"
  type        = string
}

variable "vsphere_cluster" {
  description = "vSphere compute cluster name"
  type        = string
}

variable "vsphere_network" {
  description = "Port group / network name"
  type        = string
}

variable "vsphere_vm_folder" {
  description = "vSphere folder for VMs"
  type        = string
  default     = "homelab-vms"
}

variable "ubuntu_template_name" {
  description = "Name of the existing Ubuntu 24.04 template to clone from"
  type        = string
}

# ---------------------------------------------------------------------------
# Network defaults (192.168.15.x/24)
# ---------------------------------------------------------------------------

variable "ipv4_gateway" {
  description = "Default gateway for all VMs"
  type        = string
  default     = "192.168.15.1"
}

variable "dns_servers" {
  description = "DNS servers for all VMs"
  type        = list(string)
  default     = ["192.168.15.2", "8.8.8.8"]
}

variable "domain" {
  description = "DNS search domain"
  type        = string
  default     = "homelab.local"
}

# ---------------------------------------------------------------------------
# VM access
# ---------------------------------------------------------------------------

variable "ssh_public_key" {
  description = "SSH public key injected into all VMs via cloud-init"
  type        = string
  sensitive   = true
}

variable "admin_username" {
  description = "Admin user created by cloud-init"
  type        = string
  default     = "ubuntu"
}

# ---------------------------------------------------------------------------
# Windows VMs
# ---------------------------------------------------------------------------

variable "windows_template_name" {
  description = "Name of the existing Windows Server template to clone from"
  type        = string
  default     = "w2025"
}

variable "windows_admin_password" {
  description = "Local Administrator password set during Sysprep"
  type        = string
  sensitive   = true
}

variable "windows_time_zone" {
  description = "Windows time zone index (235 = E. South America Standard Time / UTC-3)"
  type        = number
  default     = 235
}

# ---------------------------------------------------------------------------
# Domain join (optional — only needed when join_domain = true)
# ---------------------------------------------------------------------------

variable "join_domain" {
  description = "Whether Windows VMs should join an Active Directory domain"
  type        = bool
  default     = false
}

variable "domain_fqdn" {
  description = "FQDN of the AD domain (e.g. corp.homelab.local)"
  type        = string
  default     = ""
}

variable "domain_admin_user" {
  description = "Domain admin username for domain join"
  type        = string
  default     = ""
  sensitive   = true
}

variable "domain_admin_password" {
  description = "Domain admin password for domain join"
  type        = string
  default     = ""
  sensitive   = true
}
