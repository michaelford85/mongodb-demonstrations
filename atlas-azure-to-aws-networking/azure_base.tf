# Shared Azure side: resource group, VNet, app subnet, NSG, NAT gateway, and
# the test VM.
#
# All of this is ALWAYS created. The VM has no public IP and no inbound access
# from the Internet: every test runs through `az vm run-command invoke`, and
# outbound access (package installs, database connections) goes through the
# NAT gateway, which also gives the VM a single stable egress IP for Option 1.

# ── Resource group ────────────────────────────────────────────────────────────

resource "azurerm_resource_group" "this" {
  name     = "${local.name_prefix}-rg"
  location = var.azure_location
  tags     = local.common_tags
}

# ── Network ───────────────────────────────────────────────────────────────────

resource "azurerm_virtual_network" "this" {
  name                = "${local.name_prefix}-vnet"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  address_space       = [var.azure_vnet_cidr]
  tags                = local.common_tags
}

resource "azurerm_subnet" "app" {
  name                 = "app"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [local.azure_app_subnet_cidr]
}

# NSG attached to the app subnet. There are NO inbound allow rules at all:
# nothing from the Internet may initiate a connection to the VM. Outbound is
# allowed by default; Option 1 adds an explicit, clearly-labelled outbound
# rule for the Atlas ports on top of it.

resource "azurerm_network_security_group" "app" {
  name                = "${local.name_prefix}-app-nsg"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.common_tags
}

resource "azurerm_subnet_network_security_group_association" "app" {
  subnet_id                 = azurerm_subnet.app.id
  network_security_group_id = azurerm_network_security_group.app.id
}

# Option 1: explicit outbound rule for the MongoDB ports. Purely educational -
# default outbound rules would already allow this - but it makes the traffic
# path visible and auditable in the portal.

resource "azurerm_network_security_rule" "out_mongodb" {
  count = var.enable_option1_public_tls ? 1 : 0

  name                        = "out-to-atlas-27015-27017"
  priority                    = 100
  direction                   = "Outbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "27015-27017"
  source_address_prefix       = local.azure_app_subnet_cidr
  destination_address_prefix  = "Internet"
  resource_group_name         = azurerm_resource_group.this.name
  network_security_group_name = azurerm_network_security_group.app.name
}

# ── NAT gateway ───────────────────────────────────────────────────────────────
#
# Gives the VM outbound Internet access (for cloud-init package installs) and,
# crucially for Option 1, a single static egress IP that can be put on the
# Atlas IP access list.

resource "azurerm_public_ip" "nat" {
  name                = "${local.name_prefix}-nat-pip"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.common_tags
}

resource "azurerm_nat_gateway" "this" {
  name                = "${local.name_prefix}-nat"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  sku_name            = "Standard"
  tags                = local.common_tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  nat_gateway_id       = azurerm_nat_gateway.this.id
  public_ip_address_id = azurerm_public_ip.nat.id
}

resource "azurerm_subnet_nat_gateway_association" "app" {
  subnet_id      = azurerm_subnet.app.id
  nat_gateway_id = azurerm_nat_gateway.this.id
}

# ── Test VM ───────────────────────────────────────────────────────────────────
#
# Small Ubuntu LTS VM. No public IP, no inbound SSH. cloud-init installs
# mongosh (from the official MongoDB repository) plus dnsutils, openssl, jq
# and curl for the checks in verify.sh.

resource "azurerm_network_interface" "vm" {
  name                = "${local.name_prefix}-vm-nic"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.common_tags

  ip_configuration {
    name                          = "internal"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Dynamic"
    # Deliberately no public_ip_address_id: the VM is reachable only via
    # `az vm run-command invoke`.
  }
}

resource "azurerm_linux_virtual_machine" "this" {
  name                  = "${local.name_prefix}-vm"
  location              = azurerm_resource_group.this.location
  resource_group_name   = azurerm_resource_group.this.name
  network_interface_ids = [azurerm_network_interface.vm.id]
  size                  = var.azure_vm_size

  # azurerm requires an SSH key even though this VM is never SSH'd into; the
  # key also leaves the door open for optional jump-box debugging.
  admin_username = "demoadmin"
  admin_ssh_key {
    username   = "demoadmin"
    public_key = file(pathexpand(var.ssh_public_key_path))
  }

  custom_data = base64encode(templatefile("${path.module}/cloud-init.yaml", {
    name_prefix = local.name_prefix
  }))

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = 30
  }

  tags = local.common_tags
}
