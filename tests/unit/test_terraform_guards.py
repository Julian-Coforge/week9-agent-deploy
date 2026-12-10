"""Guards on the Terraform code, read with python-hcl2 so `make mutation` can break them.

Each .tf file is parsed into plain values (string quotes stripped, comments dropped), and the
tests assert on those values, so reformatting a file cannot break them. No Terraform binary or
AWS credentials are needed (PLAN.md §9, §10).
"""

import re
from collections.abc import Iterator
from functools import cache
from ipaddress import ip_network
from pathlib import Path
from typing import Any, NamedTuple, cast

import hcl2
import pytest
from hcl2 import SerializationOptions

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM = REPO_ROOT / "infra/terraform"
IAM_MODULE = TERRAFORM / "modules/iam"
CI_WORKFLOW = REPO_ROOT / ".github/workflows/ci.yml"
# The shared account's prefix (PLAN.md D13), written once in Terraform, as local.prefix.
PREFIX = "cohort2-teamjulian-underwriting"
# The provider gives these neither a name argument nor tags, so they cannot carry a Name.
UNNAMEABLE_TYPES = {"aws_route", "aws_route_table_association"}
# Provider default_tags, so every resource carries them (PLAN.md §4, D13).
EXPECTED_DEFAULT_TAGS = {
    "Cohort": "cohort2",
    "Team": "teamjulian",
    "Project": "underwriting",
    "owner": "${var.owner}",
    "env": "lab",
}
# Which policy templates each role gets (PLAN.md §9, D11). exec_bedrock never gets
# execution_secret: a Bedrock task cannot read the OpenAI key. Only task_bedrock calls an AWS API.
EXPECTED_ROLE_POLICIES = {
    "exec_openai": ["execution_base", "execution_secret"],
    "exec_bedrock": ["execution_base"],
    "task_openai": [],
    "task_bedrock": ["task_bedrock"],
}
# Roles and their inline policies, plus the empty secret whose ARN exec_openai's policy names.
# No managed policy attachments and no aws_iam_policy.
IAM_MODULE_RESOURCE_TYPES = {"aws_iam_role", "aws_iam_role_policy", "aws_secretsmanager_secret"}
# What the module's policy placeholders are filled with: one repository, one log group, and the
# account id read at apply time, never written in the repo.
EXPECTED_POLICY_VALUES = {
    "account_id": "${data.aws_caller_identity.current.account_id}",
    "repository_arn": "arn:aws:ecr:${local.region}:${local.account_id}:repository/${local.prefix}",
    "log_group_arn": (
        "arn:aws:logs:${local.region}:${local.account_id}:log-group:/${local.prefix}/intake"
    ),
}
# GPT-6.2 Sol on Bedrock is callable only through the us. inference profile (PLAN.md D12). IAM
# checks the profile and the model in each Region it routes to, which from us-east-1 is us-east-1
# only (PLAN.md §9), so two ARNs. Built once in the root, from names and the account id.
EXPECTED_BEDROCK_LOCALS = {
    "bedrock_inference_profile_id": "us.openai.gpt-6.2-sol",
    "bedrock_inference_profile_arn": (
        "arn:aws:bedrock:${local.region}:${local.account_id}:inference-profile/"
        "${local.bedrock_inference_profile_id}"
    ),
    "bedrock_foundation_model_arn": (
        "arn:aws:bedrock:${local.region}::foundation-model/openai.gpt-6.2-sol"
    ),
}
# The task role and the bedrock-runtime endpoint policy both name these, from the same locals.
BEDROCK_MODEL_ARN_INPUTS = {
    "bedrock_inference_profile_arn": "${local.bedrock_inference_profile_arn}",
    "bedrock_foundation_model_arn": "${local.bedrock_foundation_model_arn}",
}
EXPECTED_IAM_MODULE_INPUTS = {
    "source": "./modules/iam",
    "prefix": "${local.prefix}",
    "account_id": "${local.account_id}",
    "repository_arn": "${local.repository_arn}",
    "log_group_arn": "${local.log_group_arn}",
    **BEDROCK_MODEL_ARN_INPUTS,
}
# The value of a secret would be stored in Terraform state; the owner puts it from their shell.
SECRET_VALUE_RESOURCE = "aws_secretsmanager_secret_version"
OPTIONS = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)


class Resource(NamedTuple):
    """One resource block. References inside a body are local to its module."""

    module: str  # "root", or the folder name under modules/
    kind: str  # resource type, such as "aws_vpc"
    label: str  # the block's own name, such as "this"
    body: dict[str, Any]


Peer = tuple[tuple[str, str], ...]


class SecurityGroupRule(NamedTuple):
    """One standalone rule: the group it belongs to, what it allows, and the other side."""

    module: str
    security_group_id: str
    ip_protocol: str
    from_port: int | None
    to_port: int | None
    peer: Peer  # every source or destination argument the rule sets, sorted


# ---------- network (PLAN.md §2a, §9) ----------
RULE_TYPES = {
    "ingress": "aws_vpc_security_group_ingress_rule",
    "egress": "aws_vpc_security_group_egress_rule",
}
# The arguments that name a rule's other side. A rule sets exactly one of them.
PEER_ARGUMENTS = ("cidr_ipv4", "cidr_ipv6", "prefix_list_id", "referenced_security_group_id")
# Security groups as each module refers to them.
BEDROCK_TASK_SG = ("network", "${aws_security_group.bedrock_task.id}")
ENDPOINT_SG = ("network", "${aws_security_group.endpoint.id}")
OPENAI_TASK_SG = ("nat", "${aws_security_group.openai_task.id}")
# The same endpoint security group, as modules/nat receives it from the root.
NAT_ENDPOINT_SG = ("nat", "${var.endpoint_security_group_id}")
HTTPS = ("tcp", 443, 443)
FROM_BEDROCK_TASK: Peer = (
    ("referenced_security_group_id", "${aws_security_group.bedrock_task.id}"),
)
TO_ENDPOINTS: Peer = (("referenced_security_group_id", "${aws_security_group.endpoint.id}"),)
# ECR image layers are served from S3, outside the VPC CIDR, through the S3 gateway endpoint.
TO_S3: Peer = (("prefix_list_id", "${data.aws_ec2_managed_prefix_list.s3.id}"),)
FROM_OPENAI_TASK: Peer = (("referenced_security_group_id", "${aws_security_group.openai_task.id}"),)
TO_INTERNET: Peer = (("cidr_ipv4", "0.0.0.0/0"),)
# Only the endpoint security group admits anything. Nothing can open a connection to a task.
SECURITY_GROUPS_WITH_INGRESS = {ENDPOINT_SG, NAT_ENDPOINT_SG}
# Only tasks open connections. The endpoint security group has no egress rule at all.
SECURITY_GROUPS_WITH_EGRESS = {BEDROCK_TASK_SG, OPENAI_TASK_SG}
# Rules and routes written inline inside these resources would hide from the queries above, so
# they must be standalone aws_vpc_security_group_*_rule and aws_route resources.
INLINE_RULE_ARGUMENTS = {"aws_security_group": {"ingress", "egress"}, "aws_route_table": {"route"}}
# The older standalone rule type mixes ingress and egress in one resource; the new types do not.
LEGACY_RULE_TYPE = "aws_security_group_rule"
EXPECTED_INGRESS_RULES = [
    SecurityGroupRule("nat", "${var.endpoint_security_group_id}", *HTTPS, FROM_OPENAI_TASK),
    SecurityGroupRule("network", "${aws_security_group.endpoint.id}", *HTTPS, FROM_BEDROCK_TASK),
]
# The OpenAI variant calls api.openai.com, whose addresses are not fixed, so 443 to anywhere.
EXPECTED_OPENAI_TASK_EGRESS = [
    SecurityGroupRule("nat", "${aws_security_group.openai_task.id}", *HTTPS, TO_INTERNET),
]
EXPECTED_NETWORK_MODULE_INPUTS = {
    "source": "./modules/network",
    "prefix": "${local.prefix}",
    "vpc_cidr": "${local.vpc_cidr}",
    "bedrock_subnet_cidr": "${local.subnet_cidrs.private_bedrock}",
    "availability_zone": "${local.availability_zone}",
}
EXPECTED_VPC_SETTINGS = {
    "cidr_block": "${var.vpc_cidr}",
    # Private DNS on the interface endpoints needs both.
    "enable_dns_support": True,
    "enable_dns_hostnames": True,
}
# Ranges already taken in the shared account; 172.31.0.0/16 is the default VPC. Ours must not
# equal or overlap any of them.
TAKEN_CIDRS = ["10.0.0.0/16", "10.40.0.0/16", "10.43.0.0/16", "10.50.0.0/16", "172.31.0.0/16"]

# ---------- endpoints (PLAN.md §2a) ----------
ENDPOINTS_MODULE = TERRAFORM / "modules/endpoints"
REGIONAL_SERVICE = "com.amazonaws.${data.aws_region.current.region}"
# Model calls, image pull (ECR API and registry) and container logs. Each costs money every hour
# it exists, so the list is exact.
EXPECTED_INTERFACE_SERVICES = ["bedrock-runtime", "ecr.api", "ecr.dkr", "logs"]
# Service => its endpoint policy template. Only bedrock-runtime gets one: the rest keep AWS's
# default policy, and their callers are already limited by the execution roles.
EXPECTED_ENDPOINT_POLICY_TEMPLATES = {"bedrock-runtime": "bedrock_runtime"}
EXPECTED_ENDPOINT_POLICY = (
    "${each.value == null ? null : "
    'templatefile("${path.module}/policies/${each.value}.json.tftpl", local.policy_values)}'
)
# One resource per module, keyed (module, label).
EXPECTED_INTERFACE_ENDPOINT_SERVICES = {
    ("endpoints", "interface"): (
        "${local.interface_endpoints}",
        f"{REGIONAL_SERVICE}.${{each.key}}",
    ),
    # Only the OpenAI variant reads a secret, so its endpoint is created and billed with the NAT.
    ("nat", "secretsmanager"): (None, f"{REGIONAL_SERVICE}.secretsmanager"),
}
# Private DNS makes the usual service names resolve to the endpoints, so the task needs no route.
EXPECTED_INTERFACE_PRIVATE_DNS = {
    ("endpoints", "interface"): (True,),
    ("nat", "secretsmanager"): (True,),
}
EXPECTED_INTERFACE_PLACEMENT = {
    ("endpoints", "interface"): (
        ["${var.bedrock_subnet_id}"],
        ["${var.endpoint_security_group_id}"],
    ),
    ("nat", "secretsmanager"): (
        ["${aws_subnet.private_openai.id}"],
        ["${var.endpoint_security_group_id}"],
    ),
}
EXPECTED_GATEWAY_ENDPOINTS = {
    ("endpoints", "s3"): (f"{REGIONAL_SERVICE}.s3", ["${var.bedrock_route_table_id}"]),
}
EXPECTED_ENDPOINTS_MODULE_INPUTS = {
    "source": "./modules/endpoints",
    "prefix": "${local.prefix}",
    "vpc_id": "${module.network.vpc_id}",
    "bedrock_subnet_id": "${module.network.bedrock_subnet_id}",
    "bedrock_route_table_id": "${module.network.bedrock_route_table_id}",
    "endpoint_security_group_id": "${module.network.endpoint_security_group_id}",
    **BEDROCK_MODEL_ARN_INPUTS,
}
ENDPOINT_POLICY_TEMPLATES = ENDPOINTS_MODULE / "policies"

# ---------- nat (PLAN.md §2a, §9) ----------
# The only resource types that give a path to or from the internet. They may live in modules/nat
# only, which the root creates only while enable_openai_variant is true.
INTERNET_FACING_TYPES = {"aws_internet_gateway", "aws_nat_gateway", "aws_eip", "aws_route"}
EXPECTED_NAT_SWITCH = {
    "count": "${var.enable_openai_variant ? 1 : 0}",
    "variable": {"type": "bool", "default": False},
}
# No input names a private-bedrock resource, so nothing in modules/nat can route or open it.
EXPECTED_NAT_MODULE_INPUTS = {
    "source": "./modules/nat",
    "count": EXPECTED_NAT_SWITCH["count"],
    "prefix": "${local.prefix}",
    "vpc_id": "${module.network.vpc_id}",
    "availability_zone": "${local.availability_zone}",
    "public_subnet_cidr": "${local.subnet_cidrs.public}",
    "private_openai_subnet_cidr": "${local.subnet_cidrs.private_openai}",
    "endpoint_security_group_id": "${module.network.endpoint_security_group_id}",
}

# ---------- ecr (PLAN.md §9, §10) ----------
EXPECTED_ECR_MODULE_INPUTS = {"source": "./modules/ecr", "prefix": "${local.prefix}"}

# ---------- ecs (PLAN.md §9, §10) ----------
# Log group names are paths, so the one log group is the one name that starts with a slash
# instead of the prefix (PLAN.md D13). Exact type and name: no other name gets the exception.
LOG_GROUP = ("aws_cloudwatch_log_group", "/${var.prefix}/intake")
ECS_MODULE = TERRAFORM / "modules/ecs"
CONTAINER_TEMPLATES = ECS_MODULE / "container_definitions"
EXPECTED_ECS_MODULE_INPUTS = {
    "source": "./modules/ecs",
    "prefix": "${local.prefix}",
    "repository_url": "${module.ecr.repository_url}",
    "image_digest": "${var.image_digest}",
    "role_arns": "${module.iam.role_arns}",
    "openai_secret_arn": "${module.iam.openai_secret_arn}",
    "openai_base_url": "${var.openai_base_url}",
    "bedrock_inference_profile_id": "${local.bedrock_inference_profile_id}",
}
# Which roles each task variant runs under (PLAN.md §9, D11). The OpenAI task runs under the one
# execution role that may read the OpenAI key; the Bedrock task under the one that may not.
EXPECTED_TASK_VARIANTS = {
    "openai": {"execution_role": "exec_openai", "task_role": "task_openai"},
    "bedrock": {"execution_role": "exec_bedrock", "task_role": "task_bedrock"},
}
# One task definition per variant, and none until an image is pushed: the image is referenced by
# digest, and the digest exists only after the push (PLAN.md §2 row 4).
EXPECTED_TASK_DEFINITION_FOR_EACH = (
    "${{for variant, roles in local.task_variants : variant => roles if var.image_digest != null}}"
)
EXPECTED_TASK_DEFINITION_PLATFORM = (
    ["FARGATE"],
    "awsvpc",
    [{"operating_system_family": "LINUX", "cpu_architecture": "ARM64"}],
)
# 0.25 vCPU and 0.5 GB, Fargate's smallest size (PLAN.md §2 row 4).
EXPECTED_TASK_DEFINITION_SIZE = ("256", "512")
EXPECTED_TASK_DEFINITION_ROLES = (
    "${var.role_arns[each.value.execution_role]}",
    "${var.role_arns[each.value.task_role]}",
)
EXPECTED_CONTAINER_DEFINITIONS = (
    '${templatefile("${path.module}/container_definitions/${each.key}.json.tftpl", '
    "local.template_values)}"
)
TEMPLATE_PLACEHOLDER = re.compile(r"\$\{(\w+)\}")
# The image digest variable: null until the first push, and only ever a digest, never a tag.
EXPECTED_IMAGE_DIGEST_VARIABLE = {"type": "string", "default": None}
A_DIGEST = "sha256:" + "0123456789abcdef" * 4
# Where the OpenAI task sends its requests. The key is provisioned through Azure Foundry, and
# the address names the owner's resource, so it has no default and is never written in the repo.
EXPECTED_OPENAI_BASE_URL_VARIABLE = {"type": "string", "default": None}

# ---------- root outputs (PLAN.md §1) ----------
# scripts/aws_run_task.sh reads run_task and nothing else, so the command it builds comes from
# what Terraform created.
EXPECTED_RUN_TASK_SETTINGS = {
    "region": "${local.region}",
    "cluster": "${module.ecs.cluster_name}",
    "container_name": "${module.ecs.container_name}",
}
# The OpenAI variant is runnable only while its task definition (image_digest set) and its
# network path (module.nat) both exist; otherwise null, which the script refuses.
EXPECTED_RUN_TASK_OPENAI = (
    '${contains(keys(module.ecs.task_definition_arns), "openai") && var.enable_openai_variant ? '
    '{task_definition_arn = module.ecs.task_definition_arns["openai"], '
    "subnet_id = module.nat[0].private_openai_subnet_id, "
    "security_group_id = module.nat[0].openai_task_security_group_id} : null}"
)
# The Bedrock path (module.network) always exists, so the Bedrock variant is runnable as soon as
# its task definition exists. It runs in private-bedrock, which has no route out of the VPC.
EXPECTED_RUN_TASK_BEDROCK = (
    '${contains(keys(module.ecs.task_definition_arns), "bedrock") ? '
    '{task_definition_arn = module.ecs.task_definition_arns["bedrock"], '
    "subnet_id = module.network.bedrock_subnet_id, "
    "security_group_id = module.network.bedrock_task_security_group_id} : null}"
)
EXPECTED_NETWORK_OUTPUTS = {
    "vpc_id": "${aws_vpc.this.id}",
    "bedrock_subnet_id": "${aws_subnet.private_bedrock.id}",
    "bedrock_route_table_id": "${aws_route_table.private_bedrock.id}",
    "endpoint_security_group_id": "${aws_security_group.endpoint.id}",
    "bedrock_task_security_group_id": "${aws_security_group.bedrock_task.id}",
}
# The OpenAI task runs in the private-openai subnet, whose default route is the NAT gateway.
EXPECTED_NAT_OUTPUTS = {
    "private_openai_subnet_id": "${aws_subnet.private_openai.id}",
    "openai_task_security_group_id": "${aws_security_group.openai_task.id}",
}
EXPECTED_REPOSITORY_URL_OUTPUT = "${module.ecr.repository_url}"
# The ARN with its revision, so a run names the exact definition this apply registered.
EXPECTED_ECS_OUTPUTS = {
    "cluster_name": "${aws_ecs_cluster.this.name}",
    "container_name": "${local.container_name}",
    "task_definition_arns": (
        "${{for variant, definition in aws_ecs_task_definition.this : variant => definition.arn}}"
    ),
}


@cache
def _parsed(path: Path) -> dict[str, Any]:
    # parses().serialize() is typed (StartRule -> Any); hcl2.loads returns a bare dict, which
    # pyright strict reports as partially unknown.
    return cast(dict[str, Any], hcl2.parses(path.read_text()).serialize(OPTIONS))


def _tf_files() -> list[Path]:
    """Every .tf file, found by a glob so a new module is covered the day it lands."""
    return sorted(path for path in TERRAFORM.rglob("*.tf") if ".terraform" not in path.parts)


def _relative(path: Path) -> str:
    return str(path.relative_to(REPO_ROOT))


def _locals(path: Path) -> dict[str, Any]:
    return {key: value for block in _parsed(path).get("locals", []) for key, value in block.items()}


def _module_of(path: Path) -> str:
    return "root" if path.parent == TERRAFORM else path.parent.name


def _resources(path: Path) -> list[Resource]:
    return [
        Resource(_module_of(path), kind, label, body)
        for block in _parsed(path).get("resource", [])
        for kind, named in block.items()
        for label, body in named.items()
    ]


def _resource_types(paths: list[Path]) -> set[str]:
    return {resource.kind for path in paths for resource in _resources(path)}


def _all_resources() -> list[Resource]:
    return [resource for path in _tf_files() for resource in _resources(path)]


def _of_kind(kind: str) -> list[Resource]:
    return [resource for resource in _all_resources() if resource.kind == kind]


def _peer(body: dict[str, Any]) -> Peer:
    return tuple(sorted((key, str(body[key])) for key in PEER_ARGUMENTS if key in body))


def _rules(direction: str) -> list[SecurityGroupRule]:
    return sorted(
        SecurityGroupRule(
            rule.module,
            rule.body["security_group_id"],
            rule.body["ip_protocol"],
            rule.body.get("from_port"),
            rule.body.get("to_port"),
            _peer(rule.body),
        )
        for rule in _of_kind(RULE_TYPES[direction])
    )


def _groups_with_rules(direction: str) -> set[tuple[str, str]]:
    return {(rule.module, rule.security_group_id) for rule in _rules(direction)}


def _rules_on(direction: str, group: tuple[str, str]) -> list[SecurityGroupRule]:
    return [rule for rule in _rules(direction) if (rule.module, rule.security_group_id) == group]


def _inline_rules() -> list[str]:
    return [
        f"{resource.module}: {resource.kind}.{resource.label}.{argument}"
        for resource in _all_resources()
        for argument in sorted(
            INLINE_RULE_ARGUMENTS.get(resource.kind, set()) & resource.body.keys()
        )
    ]


def _overlapping_taken_ranges(cidr: str) -> list[str]:
    ours = ip_network(cidr)
    return [taken for taken in TAKEN_CIDRS if ours.overlaps(ip_network(taken))]


def _endpoint_values(endpoint_type: str, *keys: str) -> dict[tuple[str, str], tuple[Any, ...]]:
    """The named arguments of each VPC endpoint of one type, keyed (module, label)."""
    return {
        (endpoint.module, endpoint.label): tuple(endpoint.body.get(key) for key in keys)
        for endpoint in _of_kind("aws_vpc_endpoint")
        if endpoint.body.get("vpc_endpoint_type") == endpoint_type
    }


def _endpoint_policy_templates() -> dict[str, str]:
    """Each interface service that carries an endpoint policy, and its template's name."""
    endpoints = _locals(ENDPOINTS_MODULE / "main.tf")["interface_endpoints"]
    return {service: template for service, template in endpoints.items() if template is not None}


def _endpoint_policy_placeholders() -> set[str]:
    return {
        name
        for path in ENDPOINT_POLICY_TEMPLATES.iterdir()
        for name in TEMPLATE_PLACEHOLDER.findall(path.read_text())
    }


def _route_modules() -> set[str]:
    return {route.module for route in _of_kind("aws_route")}


def _routes_on_tables_outside_nat() -> list[str]:
    """Each aws_route whose table is not an aws_route_table declared in modules/nat."""
    nat_tables = {
        f"${{aws_route_table.{table.label}.id}}"
        for table in _of_kind("aws_route_table")
        if table.module == "nat"
    }
    return [
        f"{route.module}: aws_route.{route.label} -> {route.body['route_table_id']}"
        for route in _of_kind("aws_route")
        if route.body["route_table_id"] not in nat_tables
    ]


def _nat_switch() -> dict[str, Any]:
    [variable] = [
        block["enable_openai_variant"]
        for block in _parsed(TERRAFORM / "variables.tf")["variable"]
        if "enable_openai_variant" in block
    ]
    return {
        "count": _module_call("nat").get("count"),
        "variable": {key: variable.get(key) for key in ("type", "default")},
    }


def _only(module: str, kind: str) -> dict[str, Any]:
    """The body of the one resource of this type in this module."""
    [resource] = [resource for resource in _of_kind(kind) if resource.module == module]
    return resource.body


def _as_root_reference(module_value: str) -> str:
    """A module's name, written as the root writes it: var.prefix there is local.prefix here."""
    return module_value.replace("${var.prefix}", "${local.prefix}")


def _variable(name: str) -> dict[str, Any]:
    [variable] = [
        block[name] for block in _parsed(TERRAFORM / "variables.tf")["variable"] if name in block
    ]
    return cast(dict[str, Any], variable)


def _validation_condition(variable: str) -> str:
    [rule] = _variable(variable)["validation"]
    return cast(str, rule["condition"])


def _image_digest_condition() -> str:
    return _validation_condition("image_digest")


def _accepted(variable: str, value: str) -> bool:
    """Apply the validation's pattern as Terraform's regex() does: a search, not a full match."""
    [pattern] = re.findall(r'regex\("([^"]+)"', _validation_condition(variable))
    return re.search(pattern, value) is not None


def _image_digest_accepted(value: str) -> bool:
    return _accepted("image_digest", value)


def _container_template_names() -> list[str]:
    return sorted(path.name.removesuffix(".json.tftpl") for path in CONTAINER_TEMPLATES.iterdir())


def _container_template_placeholders() -> set[str]:
    return {
        name
        for path in CONTAINER_TEMPLATES.iterdir()
        for name in TEMPLATE_PLACEHOLDER.findall(path.read_text())
    }


def _output_values(path: Path) -> dict[str, Any]:
    """Each output's value in one outputs.tf, keyed by output name."""
    return {
        name: body["value"] for block in _parsed(path)["output"] for name, body in block.items()
    }


def _task_definition_values(*keys: str) -> tuple[Any, ...]:
    body = _only("ecs", "aws_ecs_task_definition")
    return tuple(body.get(key) for key in keys)


def _modules_declaring(kinds: set[str]) -> set[str]:
    return {resource.module for resource in _all_resources() if resource.kind in kinds}


def _vpc_settings() -> dict[str, Any]:
    [vpc] = _of_kind("aws_vpc")
    return {key: vpc.body.get(key) for key in EXPECTED_VPC_SETTINGS}


def _name_prefix(path: Path) -> str:
    """Root files name things from local.prefix; modules receive it as var.prefix."""
    return "${local.prefix}" if path.parent == TERRAFORM else "${var.prefix}"


def _names(body: dict[str, Any]) -> list[str]:
    """The resource's name argument and its Name tag, whichever it has.

    A task definition's name argument is `family`.
    """
    tags = body.get("tags")
    name_tag = cast(dict[str, Any], tags).get("Name") if isinstance(tags, dict) else None
    named = (body.get("name"), body.get("family"), name_tag)
    return [str(value) for value in named if value is not None]


def _unprefixed_names() -> list[str]:
    return [
        f"{_relative(path)}: {name}"
        for path in _tf_files()
        for resource in _resources(path)
        for name in _names(resource.body)
        if not name.startswith(_name_prefix(path)) and (resource.kind, name) != LOG_GROUP
    ]


def _unnamed_resources() -> list[str]:
    return [
        f"{resource.module}: {resource.kind}.{resource.label}"
        for resource in _all_resources()
        if resource.kind not in UNNAMEABLE_TYPES and not _names(resource.body)
    ]


def _module_call(name: str) -> dict[str, Any]:
    [call] = [block[name] for block in _parsed(TERRAFORM / "main.tf")["module"] if name in block]
    return cast(dict[str, Any], call)


def _strings(value: object) -> Iterator[str]:
    """Every string in a parsed file, keys and block labels included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in cast(dict[str, object], value).items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in cast(list[object], value):
            yield from _strings(item)


def _prefix_literals() -> list[tuple[str, str]]:
    """(file, string) for each string in the Terraform code that contains the prefix."""
    return [
        (_relative(path), text)
        for path in _tf_files()
        for text in _strings(_parsed(path))
        if PREFIX in text
    ]


def _default_tags() -> dict[str, str]:
    [provider] = _parsed(TERRAFORM / "main.tf")["provider"]
    [default_tags] = provider["aws"]["default_tags"]
    return cast(dict[str, str], default_tags["tags"])


def _required_version() -> str:
    [block] = _parsed(TERRAFORM / "versions.tf")["terraform"]
    return cast(str, block["required_version"])


def _ci_terraform_versions() -> list[str]:
    """Every `terraform_version:` value in the CI workflow (there is no YAML parser installed)."""
    lines = CI_WORKFLOW.read_text().splitlines()
    pairs = (line.strip().partition(":") for line in lines)
    return [value.strip().strip("\"'") for key, _, value in pairs if key == "terraform_version"]


# ---------- IAM module ----------
def test_role_policy_map_equals_expected() -> None:
    assert _locals(IAM_MODULE / "main.tf")["role_policies"] == EXPECTED_ROLE_POLICIES


def test_iam_module_contains_only_roles_and_inline_policies() -> None:
    assert _resource_types(sorted(IAM_MODULE.glob("*.tf"))) == IAM_MODULE_RESOURCE_TYPES


def test_iam_module_inputs_come_from_root_locals() -> None:
    assert _module_call("iam") == EXPECTED_IAM_MODULE_INPUTS


def test_policy_values_name_one_repository_and_one_log_group() -> None:
    root_locals = _locals(TERRAFORM / "main.tf")

    policy_values = {key: root_locals.get(key) for key in EXPECTED_POLICY_VALUES}

    assert policy_values == EXPECTED_POLICY_VALUES


def test_bedrock_locals_name_one_inference_profile_and_its_us_east_1_model() -> None:
    root_locals = _locals(TERRAFORM / "main.tf")

    bedrock_locals = {key: root_locals.get(key) for key in EXPECTED_BEDROCK_LOCALS}

    assert bedrock_locals == EXPECTED_BEDROCK_LOCALS


# ---------- network: security groups ----------
def test_task_security_group_has_no_ingress_rules() -> None:
    assert _groups_with_rules("ingress") == SECURITY_GROUPS_WITH_INGRESS


def test_endpoint_security_group_has_no_egress_rules() -> None:
    assert _groups_with_rules("egress") == SECURITY_GROUPS_WITH_EGRESS


def test_endpoint_security_group_admits_443_from_task_security_groups_only() -> None:
    assert _rules("ingress") == EXPECTED_INGRESS_RULES


def test_task_security_group_egress_is_443_only() -> None:
    ports = {
        (rule.ip_protocol, rule.from_port, rule.to_port)
        for rule in _rules_on("egress", BEDROCK_TASK_SG)
    }

    assert ports == {HTTPS}


def test_task_security_group_egress_reaches_endpoints_and_s3_only() -> None:
    peers = [rule.peer for rule in _rules_on("egress", BEDROCK_TASK_SG)]

    assert sorted(peers) == sorted([TO_ENDPOINTS, TO_S3])


def test_security_group_rules_and_routes_are_standalone_resources() -> None:
    assert _inline_rules() == []
    assert LEGACY_RULE_TYPE not in _resource_types(_tf_files())


# ---------- network: VPC ----------
def test_network_module_inputs_come_from_root_locals() -> None:
    assert _module_call("network") == EXPECTED_NETWORK_MODULE_INPUTS


def test_vpc_uses_root_cidr_with_dns_support_and_hostnames() -> None:
    assert _vpc_settings() == EXPECTED_VPC_SETTINGS


def test_vpc_cidr_overlaps_no_taken_range() -> None:
    assert _overlapping_taken_ranges(_locals(TERRAFORM / "main.tf")["vpc_cidr"]) == []


def test_overlap_check_when_range_sits_inside_a_taken_one_reports_it() -> None:
    # The check itself, so the test above cannot pass by never finding anything.
    assert _overlapping_taken_ranges("10.40.128.0/17") == ["10.40.0.0/16"]


# ---------- endpoints ----------
def test_endpoints_module_inputs_come_from_network_outputs() -> None:
    assert _module_call("endpoints") == EXPECTED_ENDPOINTS_MODULE_INPUTS


def test_interface_endpoint_services_are_bedrock_runtime_ecr_api_ecr_dkr_and_logs() -> None:
    services = sorted(_locals(ENDPOINTS_MODULE / "main.tf")["interface_endpoints"])

    assert services == EXPECTED_INTERFACE_SERVICES


def test_interface_endpoint_policy_only_on_bedrock_runtime() -> None:
    assert _endpoint_policy_templates() == EXPECTED_ENDPOINT_POLICY_TEMPLATES


def test_interface_endpoint_policy_renders_the_template_its_service_names() -> None:
    assert _endpoint_values("Interface", "policy") == {
        ("endpoints", "interface"): (EXPECTED_ENDPOINT_POLICY,),
        ("nat", "secretsmanager"): (None,),
    }


def test_endpoint_policy_templates_use_exactly_the_values_the_module_passes() -> None:
    passed = set(_locals(ENDPOINTS_MODULE / "main.tf")["policy_values"])

    assert _endpoint_policy_placeholders() == passed


@pytest.mark.parametrize("module", ["iam", "endpoints"], ids=str)
def test_bedrock_model_arns_reach_module_from_the_same_root_locals(module: str) -> None:
    call = _module_call(module)

    arns = {key: call.get(key) for key in BEDROCK_MODEL_ARN_INPUTS}

    assert arns == BEDROCK_MODEL_ARN_INPUTS


def test_interface_endpoints_are_one_resource_per_listed_service() -> None:
    services = _endpoint_values("Interface", "for_each", "service_name")

    assert services == EXPECTED_INTERFACE_ENDPOINT_SERVICES


def test_interface_endpoints_have_private_dns_on() -> None:
    assert _endpoint_values("Interface", "private_dns_enabled") == EXPECTED_INTERFACE_PRIVATE_DNS


def test_interface_endpoints_sit_behind_the_endpoint_security_group() -> None:
    placement = _endpoint_values("Interface", "subnet_ids", "security_group_ids")

    assert placement == EXPECTED_INTERFACE_PLACEMENT


def test_s3_gateway_endpoint_attaches_to_the_bedrock_route_table_only() -> None:
    gateways = _endpoint_values("Gateway", "service_name", "route_table_ids")

    assert gateways == EXPECTED_GATEWAY_ENDPOINTS


# ---------- nat ----------
def test_bedrock_route_table_has_no_default_route() -> None:
    # Every route lives in modules/nat on a table declared there, and the module is given no
    # private-bedrock resource, so nothing can add a route to the private-bedrock table.
    assert _route_modules() == {"nat"}
    assert _routes_on_tables_outside_nat() == []
    assert _module_call("nat") == EXPECTED_NAT_MODULE_INPUTS


def test_nat_resources_are_gated_by_enable_openai_variant() -> None:
    assert _nat_switch() == EXPECTED_NAT_SWITCH
    assert _modules_declaring(INTERNET_FACING_TYPES) == {"nat"}


def test_openai_task_security_group_egress_is_443_to_the_internet_only() -> None:
    assert _rules_on("egress", OPENAI_TASK_SG) == EXPECTED_OPENAI_TASK_EGRESS


# ---------- ecr ----------
def test_ecr_repository_tags_are_immutable() -> None:
    # A pushed tag can never point at another image, so a digest read once stays the release.
    assert _only("ecr", "aws_ecr_repository")["image_tag_mutability"] == "IMMUTABLE"


def test_ecr_repository_scans_on_push() -> None:
    scanning = _only("ecr", "aws_ecr_repository")["image_scanning_configuration"]

    assert scanning == [{"scan_on_push": True}]


def test_ecr_repository_is_deleted_with_its_images() -> None:
    # terraform destroy removes a repository that still holds the pushed image (PLAN.md §10).
    assert _only("ecr", "aws_ecr_repository")["force_delete"] is True


def test_ecr_repository_name_matches_the_repository_arn_the_roles_may_pull() -> None:
    name = _as_root_reference(_only("ecr", "aws_ecr_repository")["name"])

    assert _locals(TERRAFORM / "main.tf")["repository_arn"].endswith(f":repository/{name}")
    assert _module_call("ecr") == EXPECTED_ECR_MODULE_INPUTS


# ---------- ecs: cluster and log group ----------
def test_log_group_name_matches_the_log_group_arn_the_roles_may_write_to() -> None:
    name = _as_root_reference(_only("ecs", "aws_cloudwatch_log_group")["name"])

    assert _locals(TERRAFORM / "main.tf")["log_group_arn"].endswith(f":log-group:{name}")


def test_log_group_keeps_logs_for_seven_days() -> None:
    assert _only("ecs", "aws_cloudwatch_log_group")["retention_in_days"] == 7


# ---------- ecs: task definitions ----------
def test_task_variants_table_equals_expected() -> None:
    assert _locals(ECS_MODULE / "main.tf")["task_variants"] == EXPECTED_TASK_VARIANTS


def test_every_task_variant_has_a_container_template_and_known_roles() -> None:
    variants = _locals(ECS_MODULE / "main.tf")["task_variants"]

    roles = {role for row in variants.values() for role in row.values()}

    assert _container_template_names() == sorted(variants)
    assert roles <= set(_locals(IAM_MODULE / "main.tf")["role_policies"])


def test_task_definitions_are_created_only_with_an_image_digest() -> None:
    assert _task_definition_values("for_each") == (EXPECTED_TASK_DEFINITION_FOR_EACH,)


def test_task_definitions_run_on_fargate_arm64() -> None:
    platform = _task_definition_values(
        "requires_compatibilities", "network_mode", "runtime_platform"
    )

    assert platform == EXPECTED_TASK_DEFINITION_PLATFORM


def test_task_definitions_get_a_quarter_vcpu_and_half_a_gigabyte() -> None:
    assert _task_definition_values("cpu", "memory") == EXPECTED_TASK_DEFINITION_SIZE


def test_task_definition_roles_come_from_the_variants_table() -> None:
    roles = _task_definition_values("execution_role_arn", "task_role_arn")

    assert roles == EXPECTED_TASK_DEFINITION_ROLES


def test_task_definition_renders_its_variants_container_template() -> None:
    rendered = _task_definition_values("container_definitions")

    assert rendered == (EXPECTED_CONTAINER_DEFINITIONS,)


def test_container_templates_use_exactly_the_values_the_module_passes() -> None:
    passed = set(_locals(ECS_MODULE / "main.tf")["template_values"])

    assert _container_template_placeholders() == passed


def test_ecs_module_inputs_come_from_root_ecr_and_iam() -> None:
    assert _module_call("ecs") == EXPECTED_ECS_MODULE_INPUTS


def test_image_digest_variable_is_null_until_the_first_push() -> None:
    variable = _variable("image_digest")

    settings = {key: variable.get(key) for key in EXPECTED_IMAGE_DIGEST_VARIABLE}

    assert settings == EXPECTED_IMAGE_DIGEST_VARIABLE
    assert _image_digest_condition().startswith("${var.image_digest == null || ")


@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        (A_DIGEST, True),
        ("latest", False),
        ("sha256:0123abcd", False),
        (A_DIGEST + "0", False),
        ("sha256:" + "0123456789ABCDEF" * 4, False),
        (f"repository@{A_DIGEST}", False),
    ],
    ids=["digest", "tag", "short", "long", "uppercase", "image_reference"],
)
def test_image_digest_validation_accepts_only_a_sha256_digest(value: str, accepted: bool) -> None:
    assert _image_digest_accepted(value) is accepted


def test_openai_base_url_variable_has_no_default() -> None:
    variable = _variable("openai_base_url")

    settings = {key: variable.get(key) for key in EXPECTED_OPENAI_BASE_URL_VARIABLE}

    assert settings == EXPECTED_OPENAI_BASE_URL_VARIABLE


@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        ("https://example.openai.azure.com/openai/v1/", True),
        ("http://example.openai.azure.com/openai/v1/", False),
        ("example.openai.azure.com/openai/v1/", False),
        ("", False),
    ],
    ids=["https", "http", "no_scheme", "empty"],
)
def test_openai_base_url_validation_accepts_only_an_https_address(
    value: str, accepted: bool
) -> None:
    assert _accepted("openai_base_url", value) is accepted


# ---------- root outputs ----------
def test_run_task_output_names_region_cluster_and_container() -> None:
    run_task = _output_values(TERRAFORM / "outputs.tf")["run_task"]

    settings = {key: run_task.get(key) for key in EXPECTED_RUN_TASK_SETTINGS}

    assert settings == EXPECTED_RUN_TASK_SETTINGS


def test_run_task_output_has_one_entry_per_task_variant() -> None:
    variants = _output_values(TERRAFORM / "outputs.tf")["run_task"]["variants"]

    assert sorted(variants) == sorted(_locals(ECS_MODULE / "main.tf")["task_variants"])


def test_run_task_output_openai_variant_is_null_until_its_task_and_network_exist() -> None:
    variants = _output_values(TERRAFORM / "outputs.tf")["run_task"]["variants"]

    assert variants["openai"] == EXPECTED_RUN_TASK_OPENAI


def test_run_task_output_bedrock_variant_is_null_until_its_task_definition_exists() -> None:
    variants = _output_values(TERRAFORM / "outputs.tf")["run_task"]["variants"]

    assert variants["bedrock"] == EXPECTED_RUN_TASK_BEDROCK


def test_run_task_output_reads_module_outputs_that_name_the_right_resources() -> None:
    assert _output_values(ECS_MODULE / "outputs.tf") == EXPECTED_ECS_OUTPUTS
    assert _output_values(TERRAFORM / "modules/nat/outputs.tf") == EXPECTED_NAT_OUTPUTS
    assert _output_values(TERRAFORM / "modules/network/outputs.tf") == EXPECTED_NETWORK_OUTPUTS


def test_repository_url_output_is_the_ecr_repository() -> None:
    repository_url = _output_values(TERRAFORM / "outputs.tf")["repository_url"]

    assert repository_url == EXPECTED_REPOSITORY_URL_OUTPUT


# ---------- secrets ----------
def test_no_secret_value_resource_anywhere() -> None:
    assert SECRET_VALUE_RESOURCE not in _resource_types(_tf_files())


# ---------- tags ----------
def test_all_resources_have_cohort_team_project_tags() -> None:
    assert _default_tags() == EXPECTED_DEFAULT_TAGS


# ---------- prefix ----------
def test_prefix_local_is_the_shared_account_prefix() -> None:
    assert _locals(TERRAFORM / "main.tf")["prefix"] == PREFIX


def test_prefix_literal_is_written_once() -> None:
    # Comments are not parsed, so only code counts; every other name derives from local.prefix.
    assert _prefix_literals() == [("infra/terraform/main.tf", PREFIX)]


def test_all_resource_names_start_with_prefix() -> None:
    # A Name tag counts as a name: it is what the console lists a VPC, subnet or endpoint by.
    assert _unprefixed_names() == []


def test_every_resource_has_a_name_or_name_tag() -> None:
    # Without one, the shared account's console lists the resource by its ID only.
    assert _unnamed_resources() == []


# ---------- versions ----------
def test_terraform_required_version_equals_ci_pin() -> None:
    # One exact version, so a plan made locally and CI's validate run the same Terraform.
    assert [f"= {version}" for version in _ci_terraform_versions()] == [_required_version()]
