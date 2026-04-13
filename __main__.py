"""A Python Pulumi program"""

import pulumi
import pulumi_azure_native as azure_native
import pulumi_azuread as azuread
import pulumi_random as random
import pulumi_pulumiservice as pulumi_service

config = pulumi.Config()

issuer = config.require("issuer")
organisation = pulumi.get_organization()
audience = f"azure:{organisation}"

esc_project_name = config.require("projectName")

# local azure config

azure_config = azure_native.authorization.get_client_config()
azure_tenant = azure_config.tenant_id

azure_subscription_ids = config.require_object("azureSubscriptionIds")

# random string for display names
suffix = random.RandomString("suffix", 
                             length=6,
                            special=False
                             )

# create application in Entra ID
application = azuread.Application("pulumi-oidc-app-reg",
                                  display_name=pulumi.Output.format("pulumi-oidc-app-reg-{0}", suffix.result),
                                  sign_in_audience="AzureADMyOrg"
                                  )

service_principal = azuread.ServicePrincipal("esc-sp",
                                             client_id=application.client_id
                                             )


for subscription_id in azure_subscription_ids:
    CONTRIBUTOR = pulumi.Output.format("/subscriptions/{0}/providers/Microsoft.Authorization/roleDefinitions/b24988ac-6180-42a0-ab88-20f7382dd24c", subscription_id)

    role_assignment = azure_native.authorization.RoleAssignment("esc-role-assignment",
                                                                role_definition_id=CONTRIBUTOR,
                                                                principal_id=service_principal.object_id,
                                                                principal_type="ServicePrincipal",
                                                                scope=pulumi.Output.format("/subscriptions/{0}", subscription_id)
                                                                )
    
    esc_env_name = f"{config.require("envName")}-{subscription_id}"

    subject_esc = pulumi.Output.format("pulumi:environments:org:{0}:env:{1}/{2}", organisation, esc_project_name, esc_env_name)

    federated_identity_credential = azuread.ApplicationFederatedIdentityCredential("esc-federated-identity-credential",
                                                                                    application_id=application.id,
                                                                                    display_name=pulumi.Output.format("pulumi-env-oidc-fic-{0}-esc", suffix.result),
                                                                                    description="Federated credentials for Pulumi ESC",
                                                                                    audiences=[audience],
                                                                                    issuer=issuer,
                                                                                    subject=subject_esc
                                                                                    )

    env_data = pulumi.Output.all(application.client_id, azure_tenant, subscription_id).apply(lambda args: f"""values:
        azure: 
            login:
                fn::open::azure-login:
                    clientId: "{args[0]}"
                    tenantId: "{args[1]}"
                    subscriptionId: "{args[2]}"
                    oidc: true
        environmentVariables:
            ARM_USE_OIDC: true
            ARM_CLIENT_ID: "${{azure.login.clientId}}"
            ARM_TENANT_ID: "${{azure.login.tenantId}}"
            ARM_OIDC_TOKEN: "${{azure.login.oidc.token}}"
            ARM_SUBSCRIPTION_ID: "${{azure.login.subscriptionId}}"
                                """)

    env = pulumi_service.Environment("env", 
                                    organization=organisation,
                                    project=esc_project_name,
                                    name=esc_env_name,
                                    yaml=env_data.apply(lambda data: pulumi.asset.StringAsset(data))
                                    )

    azure_account = pulumi_service.InsightsAccount(f"account-{subscription_id}",
                                                account_name=f"account-{subscription_id}",
                                                environment=pulumi.Output.format("{0}/{1}", env.project, env.name),
                                                provider=pulumi_service.CloudProvider.AZURE_NATIVE,
                                                    scan_schedule=pulumi_service.ScanSchedule.DAILY,
                                                    organization_name=organisation
                                                )