// Two-VM research lab: an always-on agent box that runs the Claude Code orchestrators, and a large
// compute box that cbox starts on demand and deallocates when idle.
//
// Neither VM has a public IP and the NSG allows no inbound traffic: you reach the agent box over
// Tailscale, and the agent box reaches the compute box over the private subnet. The agent box's managed
// identity can start and stop the compute box and nothing else.
//
//   az group create -n rg-research-lab -l northcentralus
//   az deployment group create -g rg-research-lab -f azure/main.bicep \
//     -p sshPublicKey="$(cat ~/.ssh/id_ed25519.pub)" tailscaleAuthKey=<one-time key>

@description('Region for every resource.')
param location string = resourceGroup().location

@description('Admin user on both VMs.')
param adminUsername string = 'researcher'

@description('SSH public key for the admin user.')
param sshPublicKey string

@description('Always-on VM that runs the agents.')
param agentVmSize string = 'Standard_D8as_v7'

@description('On-demand VM for heavy jobs.')
param computeVmSize string = 'Standard_F32as_v7'

@description('Run the compute box as Spot (needs Spot vCPU quota). Evicted jobs resume from checkpoint.')
param computeSpot bool = false

@description('One-time Tailscale auth key, used by cloud-init to join the agent box to your tailnet. Leave empty to join by hand.')
@secure()
param tailscaleAuthKey string = ''

var computePrivateIp = '10.40.1.10'
var ubuntu = {
  publisher: 'Canonical'
  offer: 'ubuntu-24_04-lts'
  sku: 'server'
  version: 'latest'
}
var linuxConfig = {
  disablePasswordAuthentication: true
  ssh: {
    publicKeys: [
      {
        path: '/home/${adminUsername}/.ssh/authorized_keys'
        keyData: sshPublicKey
      }
    ]
  }
}
// Bicep does not interpolate multi-line strings, so the key is substituted with replace().
var agentCloudInit = empty(tailscaleAuthKey) ? '' : base64(replace('''#cloud-config
runcmd:
  - curl -fsSL https://tailscale.com/install.sh | sh
  - tailscale up --ssh --authkey=TAILSCALE_AUTH_KEY --hostname=agent-box
''', 'TAILSCALE_AUTH_KEY', tailscaleAuthKey))

// No inbound rules: the default rules deny all inbound traffic from the internet.
resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-research'
  location: location
  properties: {
    securityRules: []
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-research'
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: ['10.40.0.0/16']
    }
    subnets: [
      {
        name: 'snet-main'
        properties: {
          addressPrefix: '10.40.1.0/24'
          networkSecurityGroup: { id: nsg.id }
        }
      }
    ]
  }
}

resource agentNic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'agent-box-nic'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          subnet: { id: vnet.properties.subnets[0].id }
          privateIPAllocationMethod: 'Dynamic'
        }
      }
    ]
  }
}

resource computeNic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'compute-box-nic'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          subnet: { id: vnet.properties.subnets[0].id }
          privateIPAllocationMethod: 'Static'
          privateIPAddress: computePrivateIp
        }
      }
    ]
  }
}

resource agentBox 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'agent-box'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    hardwareProfile: { vmSize: agentVmSize }
    storageProfile: {
      imageReference: ubuntu
      osDisk: {
        createOption: 'FromImage'
        diskSizeGB: 128
        managedDisk: { storageAccountType: 'Premium_LRS' }
      }
    }
    osProfile: {
      computerName: 'agent-box'
      adminUsername: adminUsername
      linuxConfiguration: linuxConfig
      customData: empty(agentCloudInit) ? null : agentCloudInit
    }
    networkProfile: {
      networkInterfaces: [{ id: agentNic.id }]
    }
  }
}

resource computeBox 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'compute-box'
  location: location
  properties: {
    hardwareProfile: { vmSize: computeVmSize }
    priority: computeSpot ? 'Spot' : 'Regular'
    evictionPolicy: computeSpot ? 'Deallocate' : null
    billingProfile: computeSpot ? { maxPrice: -1 } : null
    storageProfile: {
      imageReference: ubuntu
      osDisk: {
        createOption: 'FromImage'
        diskSizeGB: 64
        managedDisk: { storageAccountType: 'Premium_LRS' }
      }
    }
    osProfile: {
      computerName: 'compute-box'
      adminUsername: adminUsername
      linuxConfiguration: linuxConfig
    }
    networkProfile: {
      networkInterfaces: [{ id: computeNic.id }]
    }
  }
}

// Least privilege: the agent box may start, stop and deallocate the compute box, and nothing else.
var vmContributor = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '9980e02c-c2be-4d73-94e8-173b1dc7cf3c')

resource agentCanManageCompute 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(computeBox.id, agentBox.id, vmContributor)
  scope: computeBox
  properties: {
    roleDefinitionId: vmContributor
    principalId: agentBox.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output agentPrincipalId string = agentBox.identity.principalId
output computePrivateIp string = computePrivateIp
