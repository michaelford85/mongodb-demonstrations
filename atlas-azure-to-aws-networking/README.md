# Azure-to-Atlas networking: public IP access list vs. private VPN + PrivateLink

Two ways an application running in a Microsoft Azure VNet can connect to a MongoDB Atlas cluster hosted in AWS, deployable independently or side by side:

- **Option 1 — public path over TLS with a tight IP access list.** The VM egresses through a NAT gateway with a single static IP; that IP is the only entry on the Atlas project access list. Standard SRV connection string, TLS always on.
- **Option 2 — private path: site-to-site VPN + AWS PrivateLink.** A route-based Azure VPN gateway connects over IPsec/IKEv2 to a VGW in an AWS transit VPC. An AWS PrivateLink interface endpoint terminates in that VPC and links to the Atlas private endpoint service, so database traffic never touches the public internet.

> **This is educational content.** It demonstrates networking options only. It is not a compliance recommendation, and nothing here evaluates or attests to any compliance framework.

## Architecture

Option 1 — public path:

```mermaid
flowchart LR
    subgraph Azure VNet
        VM[Test VM<br/>no public IP] --> NSG[NSG<br/>no inbound from Internet]
        VM --> NAT[NAT Gateway<br/>static public IP]
    end
    NAT -->|"TCP 27015-27017<br/>TLS enforced"| ACL[Atlas IP access list<br/>NAT IP /32] --> ATLAS[(Atlas cluster<br/>AWS)]
```

Option 2 — private path:

```mermaid
flowchart LR
    subgraph Azure VNet
        VM2[Test VM] --> VGW2[Azure VPN gateway<br/>route-based, IPsec/IKEv2]
        VM2 --> PDR[Azure DNS Private Resolver<br/>optional forwarding]
    end
    VGW2 -- "2 IPsec tunnels" --> VGW[AWS Virtual Private Gateway]
    subgraph AWS transit VPC
        VGW --> EP[PrivateLink interface endpoint<br/>ports 1024-65535]
        R53[Route 53 Resolver<br/>inbound endpoint, optional]
    end
    EP -- PrivateLink --> PES[Atlas private endpoint service] --> ATLAS2[(Atlas cluster)]
```

## Trade-offs at a glance

| Dimension | Option 1: public TLS + IP access list | Option 2: VPN + PrivateLink |
|---|---|---|
| Security boundary | Atlas TLS + auth + IP access list (single /32) | Traffic stays private end to end; no public exposure at all |
| Traffic path | Azure VM → NAT gateway → public internet → Atlas | Azure VM → IPsec tunnels over internet → VGW → PrivateLink → Atlas |
| Setup complexity | Very low: one NAT gateway, one access list entry | High: VPN gateway, customer gateway, two tunnels, endpoint service, endpoint, SG |
| Provisioning time | Minutes | 30-45 min for the Azure VPN gateway alone |
| Ongoing cost drivers | NAT gateway + its public IP (hourly), data processing | All of Option 1's NAT costs, plus VPN gateway, AWS VPN connection (per hour + per tunnel), VPC endpoint (hourly + per GB), Atlas private endpoint |
| Operational overhead | Manage the egress IP (it changes only if you delete the NAT gateway) | Two tunnels to keep up; PSK rotation; tunnel monitoring |
| Throughput | Bounded by NAT gateway; scales well | Bounded by IPsec over the internet (~1.25 Gbps/tunnel on VpnGw1AZ-class SKUs, ECMP needs active-active); a dedicated interconnect (ExpressRoute/Direct Connect) is the next step up, out of scope here |
| Failure modes | Egress IP change locks you out; access list misconfiguration | Tunnels down (PSK or IKE mismatch), route propagation missing, DNS resolving publicly, endpoint SG port range too narrow |

## Prerequisites

- `terraform` >= 1.6, `jq`, `curl`
- AWS CLI configured (`aws sts get-caller-identity` works). Optional `aws_profile` variable.
- Azure CLI logged in (`az login`) with Contributor on the target subscription. The azurerm provider needs `azure_subscription_id` (tfvars) or `ARM_SUBSCRIPTION_ID`.
- An Atlas organization with a **payment method** — private endpoints require one — and credentials in the environment:
  - Preferred: service account — `MONGODB_ATLAS_CLIENT_ID` / `MONGODB_ATLAS_CLIENT_SECRET`
  - Fallback: API key — the provider reads `MONGODB_ATLAS_PUBLIC_API_KEY` / `MONGODB_ATLAS_PRIVATE_API_KEY` (note the `_API_` in the middle)
  - Easiest way to set either: `cp .env.example .env`, fill it in — every script sources `.env` (git-ignored) before running Terraform
  - To create a new project, the key needs the **Organization Project Creator** role; otherwise set `atlas_project_id` in tfvars to deploy into an existing project (HTTP 401 `NOT_ORG_GROUP_CREATOR` means the role is missing)
- An SSH public key at `~/.ssh/id_rsa.pub` (or set `ssh_public_key_path`). The VM has no public IP and no inbound SSH; the key is a provider requirement and enables optional jump-box debugging.

## Quick start

```bash
cp .env.example .env                          # fill in Atlas credentials
cp terraform.tfvars.example terraform.tfvars  # fill in atlas_org_id, tags
./scripts/preflight.sh                         # read-only checks
./scripts/deploy.sh option1                    # plan + y/N apply
# or: ./scripts/deploy.sh option2
# or: ./scripts/deploy.sh both
./scripts/verify.sh                            # PASS/FAIL table from the VM
./scripts/destroy.sh                           # destroy after confirmation
```

All testing runs through `az vm run-command invoke` — no inbound ports are open on the VM.

### The negative test

With **only Option 2** enabled, the NAT gateway's IP is not on the Atlas access list. `verify.sh` then *expects* the public-path `mongosh` ping to fail and reports that as PASS — demonstrating that the access list, not obscurity, is what blocks the public path.

## Cost and time warning

- The **Azure VPN gateway takes 30-45 minutes** to provision (and similar to delete).
- These all bill hourly: VPN gateway, NAT gateway, AWS VPN connection, VPC endpoint, Atlas private endpoint, and the cluster itself (M20, 3 nodes).
- **Destroy everything when you are done.** A forgotten option-2 deployment costs real money per day.

## DNS: what to expect, and the forwarding toggle

Do not assume — measure. Atlas publishes the private-endpoint-aware hostnames as public DNS records that resolve to the AWS interface endpoint's **private** IPs inside the transit VPC, and the AWS endpoint DNS names (`vpce-...amazonaws.com`) are publicly resolvable too. In most cases **no DNS forwarding is needed**: `dig` on the Azure VM returns private IPs in the AWS VPC CIDR and the private SRV string just works.

If your setup resolves the Atlas hostnames to **public** Atlas IPs instead (custom resolvers on the VNet, a conditional forwarder that captures the Atlas domain, or partition quirks), re-run with:

```
./scripts/deploy.sh option2   # after setting enable_dns_forwarding = true in terraform.tfvars
```

That adds a Route 53 Resolver inbound endpoint in the transit VPC and an Azure DNS Private Resolver forwarding ruleset targeting it, for the Atlas domains (`mongodb.net.`, `mongodb.amazonaws.com.` — extend in `dns_forwarding.tf` if `dig` output shows different domains). Run `verify.sh` first; it tells you exactly which case you are in.

## Atlas for Government

The demo runs on **commercial Atlas by default**. The network design is identical on Atlas for Government: IP access lists and AWS private endpoints are supported there. Note that peering/private endpoints only work within the same AWS partition — AWS Commercial to AWS Commercial, AWS GovCloud to AWS GovCloud.

To run on Atlas for Government:

```hcl
atlas_gov           = true    # switches the provider to government API endpoints
atlas_org_id        = "..."   # an Atlas for Government org ID (invitation-only)
atlas_region        = "US_EAST_1"  # restricted to US_EAST_1, US_EAST_2, US_WEST_1, US_WEST_2
atlas_instance_size = "M20"   # smallest allowed tier; M0/M10/Flex are rejected by validation
```
Credentials must be created **in the government environment** — commercial org credentials will not work. The database user uses SCRAM-SHA-256 (the default for new password-based users). The project's region usage restriction is left at its default (commercial regions): that is FedRAMP Class C (Moderate). **FedRAMP Class D (High) requires a gov-regions-only project instead**, which this demo does not configure.

## Troubleshooting

- **VPN tunnels DOWN** (`aws ec2 describe-vpn-connections` / Azure portal): check the preshared keys match per-tunnel (each AWS tunnel has its own), and IKE version — the Azure connections use IKEv2; a peer set to IKEv1 will not come up.
- **DNS resolves to public IPs**: see the DNS section above; run `verify.sh` and read its Option 2 dig lines.
- **Endpoint connections time out**: the endpoint security group must allow inbound TCP **1024-65535** from the Azure VNet CIDR. AWS PrivateLink to Atlas uses the full ephemeral range — restricting to 27017 breaks it.
- **Some Azure nodes reach Atlas, routes broken**: check VGW route propagation is enabled on the transit route table (`propagating_vgws`) and the static `aws_vpn_connection_route` exists; on Azure, check the effective route table shows the AWS CIDR via `VirtualNetworkGateway` (verify.sh prints this).
- **Private SRV output is empty after apply**: Atlas publishes the private connection strings slightly after the endpoint link is ready. Wait a minute and run `terraform refresh`, then re-run `verify.sh`.

## Files

| File | Purpose |
|---|---|
| `atlas.tf` | Project, cluster (AWS), database user, Option 1 access list entry |
| `azure_base.tf` | Resource group, VNet, app subnet + NSG, NAT gateway, test VM |
| `option2_aws.tf` | Transit VPC, VGW, customer gateway, VPN connection, PrivateLink endpoint + SG, optional Route 53 inbound endpoint |
| `option2_azure.tf` | GatewaySubnet, VPN gateway, local network gateways, tunnel connections |
| `option2_atlas.tf` | Atlas private endpoint service + cluster re-read for the private SRV string |
| `dns_forwarding.tf` | Optional DNS forwarding (off by default) |
| `scripts/` | `preflight.sh`, `deploy.sh`, `verify.sh`, `destroy.sh` |
