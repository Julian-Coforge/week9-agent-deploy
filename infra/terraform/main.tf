locals {
  # The shared account's prefix (PLAN.md D13). The only place it is written: every named
  # resource derives from it, and a fast test fails on a second copy or an unprefixed name.
  prefix = "cohort2-teamjulian-underwriting"
  region = "us-east-1"

  account_id = data.aws_caller_identity.current.account_id
  # Built from names, not from other modules' outputs, so -target=module.iam creates the roles
  # and the secret and nothing else.
  repository_arn = "arn:aws:ecr:${local.region}:${local.account_id}:repository/${local.prefix}"
  log_group_arn  = "arn:aws:logs:${local.region}:${local.account_id}:log-group:/${local.prefix}/intake"

  # GPT-6.2 Sol on Bedrock is callable only through this inference profile (PLAN.md D12). IAM checks
  # the profile and the model in each Region the profile routes to. From us-east-1 that is
  # us-east-1 only (PLAN.md §9), so the task role and the endpoint policy name these two ARNs.
  bedrock_inference_profile_id  = "us.openai.gpt-6.2-sol"
  bedrock_inference_profile_arn = "arn:aws:bedrock:${local.region}:${local.account_id}:inference-profile/${local.bedrock_inference_profile_id}"
  bedrock_foundation_model_arn  = "arn:aws:bedrock:${local.region}::foundation-model/openai.gpt-6.2-sol"

  # Clear of every range already taken in the shared account (a fast test lists them).
  vpc_cidr = "10.90.0.0/16"
  # One AZ for every subnet: a one-off lab task does not need a second, and each AZ adds a copy
  # of every interface endpoint (PLAN.md §4).
  availability_zone = "${local.region}a"
  # Every subnet's range is numbered here, so no two modules can pick the same one.
  subnet_cidrs = {
    private_bedrock = cidrsubnet(local.vpc_cidr, 8, 0)
    private_openai  = cidrsubnet(local.vpc_cidr, 8, 1)
    public          = cidrsubnet(local.vpc_cidr, 8, 2)
  }
}

# No profile here: the owner passes AWS_PROFILE, so the admin role is chosen per command.
provider "aws" {
  region = local.region

  default_tags {
    tags = {
      Cohort  = "cohort2"
      Team    = "teamjulian"
      Project = "underwriting"
      owner   = var.owner
      env     = "lab"
    }
  }
}

data "aws_caller_identity" "current" {}

module "iam" {
  source = "./modules/iam"

  prefix                        = local.prefix
  account_id                    = local.account_id
  repository_arn                = local.repository_arn
  log_group_arn                 = local.log_group_arn
  bedrock_inference_profile_arn = local.bedrock_inference_profile_arn
  bedrock_foundation_model_arn  = local.bedrock_foundation_model_arn
}

module "network" {
  source = "./modules/network"

  prefix              = local.prefix
  vpc_cidr            = local.vpc_cidr
  bedrock_subnet_cidr = local.subnet_cidrs.private_bedrock
  availability_zone   = local.availability_zone
}

module "endpoints" {
  source = "./modules/endpoints"

  prefix                        = local.prefix
  vpc_id                        = module.network.vpc_id
  bedrock_subnet_id             = module.network.bedrock_subnet_id
  bedrock_route_table_id        = module.network.bedrock_route_table_id
  endpoint_security_group_id    = module.network.endpoint_security_group_id
  bedrock_inference_profile_arn = local.bedrock_inference_profile_arn
  bedrock_foundation_model_arn  = local.bedrock_foundation_model_arn
}

module "ecr" {
  source = "./modules/ecr"

  prefix = local.prefix
}

module "ecs" {
  source = "./modules/ecs"

  prefix                       = local.prefix
  repository_url               = module.ecr.repository_url
  image_digest                 = var.image_digest
  role_arns                    = module.iam.role_arns
  openai_secret_arn            = module.iam.openai_secret_arn
  openai_base_url              = var.openai_base_url
  bedrock_inference_profile_id = local.bedrock_inference_profile_id
}

# The internet path exists only while the OpenAI demo runs (PLAN.md §2a). Turning the variable
# off and applying destroys it and leaves the Bedrock path untouched.
module "nat" {
  count  = var.enable_openai_variant ? 1 : 0
  source = "./modules/nat"

  prefix                     = local.prefix
  vpc_id                     = module.network.vpc_id
  availability_zone          = local.availability_zone
  public_subnet_cidr         = local.subnet_cidrs.public
  private_openai_subnet_cidr = local.subnet_cidrs.private_openai
  endpoint_security_group_id = module.network.endpoint_security_group_id
}
