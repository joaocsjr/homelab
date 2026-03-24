# ---------------------------------------------------------------------------
# vSphere placement
# ---------------------------------------------------------------------------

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
  description = "Name of the existing Windows Server template to clone from"
  type        = string
}

variable "vm_name" {
  description = "VM name (also used as Windows computer name — max 15 chars)"
  type        = string

  validation {
    condition     = length(var.vm_name) <= 15
    error_message = "Windows computer name must be 15 characters or fewer."
  }
}

variable "vm_folder" {
  description = "vSphere folder path where the VM will be placed"
  type        = string
  default     = "homelab-vms"
}

# ---------------------------------------------------------------------------
# Compute
# ---------------------------------------------------------------------------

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

variable "efi_secure_boot" {
  description = "Enable EFI Secure Boot (requires template to support it)"
  type        = bool
  default     = false
}

# ---------------------------------------------------------------------------
# Network (192.168.15.x/24)
# ---------------------------------------------------------------------------

variable "ipv4_address" {
  description = "Static IPv4 address for the VM"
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

variable "dns_domain" {
  description = "DNS search domain"
  type        = string
  default     = "homelab.local"
}

# ---------------------------------------------------------------------------
# Windows Sysprep / customization
# ---------------------------------------------------------------------------

variable "local_admin_password" {
  description = "Local Administrator password set during Sysprep"
  type        = string
  sensitive   = true
}

variable "time_zone" {
  description = "Windows time zone index (85 = UTC, 235 = E. South America Standard Time)"
  type        = number
  default     = 235 # UTC-3 Brasilia
}

variable "workgroup" {
  description = "Workgroup name when not joining a domain"
  type        = string
  default     = "WORKGROUP"
}

variable "run_once_commands" {
  description = "List of commands to run once after Sysprep (e.g. enable WinRM, install Chocolatey)"
  type        = list(string)
  default = [
    "powershell -Command \"Set-ExecutionPolicy Bypass -Scope LocalMachine -Force\"",
    "powershell -Command \"Enable-PSRemoting -Force\"",
    "powershell -Command \"winrm set winrm/config/service/auth '@{Basic=\\\"true\\\"}'\""
  ]
}

# ---------------------------------------------------------------------------
# Domain join (optional)
# ---------------------------------------------------------------------------

variable "join_domain" {
  description = "Set to true to join an Active Directory domain"
  type        = bool
  default     = false
}

variable "domain_fqdn" {
  description = "FQDN of the AD domain to join (e.g. corp.homelab.local)"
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
