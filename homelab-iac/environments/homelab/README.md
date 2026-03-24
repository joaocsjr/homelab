# Ubuntu 24.04 vSphere Template — Terraform

Cria uma VM base Ubuntu 24.04 no vSphere que serve como template para clonagem de VMs (K3s nodes, workloads, etc.).

## Pré-requisitos

| Item | Detalhe |
|---|---|
| Terraform | >= 1.6.0 |
| ISO Ubuntu 24.04 | `ubuntu-24.04-live-server-amd64.iso` no datastore **ou** local para upload |
| vCenter | Acessível em `192.168.15.23` |
| Permissões vCenter | `VirtualMachine.Inventory.*`, `Datastore.FileManagement`, `Network.Assign` |

## Uso rápido

```bash
# 1. Credenciais via variáveis de ambiente (não commitar senhas)
export TF_VAR_vcenter_user="administrator@vsphere.local"
export TF_VAR_vcenter_password="sua-senha"

# 2. Inicializar
cd homelab-iac/environments/homelab
terraform init

# 3. Revisar o plano
terraform plan

# 4. Aplicar
terraform apply
```

## Opção: upload automático do ISO

Se o ISO ainda não está no datastore, edite `terraform.tfvars`:

```hcl
upload_iso     = true
iso_local_path = "/caminho/local/ubuntu-24.04-live-server-amd64.iso"
```

## Após o apply

A VM `ubuntu-2404-template` será criada no vSphere. Para convertê-la em template oficial do vSphere (imutável), execute manualmente no vCenter:

```
Botão direito na VM → Template → Convert to Template
```

Ou via govc:

```bash
govc vm.markastemplate /homelab-dc/vm/templates/ubuntu-2404-template
```

Após isso, o `vsphere_virtual_machine` no módulo `vsphere-vm` pode referenciar este template pelo nome.

## Instalar o Ubuntu manualmente

Após o `terraform apply`, a VM estará ligada com o ISO montado. Acesse via console do vCenter e instale o Ubuntu 24.04 com:

- Particionamento: LVM, disco único
- Pacotes extras: `openssh-server`, `open-vm-tools`
- Usuário: `ubuntu` com chave SSH (sem senha de root)
- cloud-init: habilitado (padrão no Ubuntu Server)

Após a instalação, remova o ISO e execute:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y open-vm-tools cloud-init cloud-initramfs-growroot
sudo cloud-init clean --logs
sudo truncate -s 0 /etc/machine-id
sudo rm -f /var/lib/dbus/machine-id
sudo shutdown -h now
```

Então converta para template no vCenter.

## Outputs

| Output | Descrição |
|---|---|
| `template_id` | MoID do template (para referência em outros módulos) |
| `template_uuid` | UUID usado em blocos `clone { template_uuid = ... }` |
| `template_guest_id` | Guest OS ID (`ubuntu64Guest`) |
