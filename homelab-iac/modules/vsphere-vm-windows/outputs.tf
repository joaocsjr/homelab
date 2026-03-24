output "vm_id" {
  description = "Managed object ID of the Windows VM"
  value       = vsphere_virtual_machine.vm.id
}

output "vm_name" {
  description = "Name of the Windows VM"
  value       = vsphere_virtual_machine.vm.name
}

output "ip_address" {
  description = "Primary IPv4 address of the Windows VM"
  value       = vsphere_virtual_machine.vm.default_ip_address
}
