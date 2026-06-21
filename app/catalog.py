"""
Canonical schema + cloud catalog.

This is the single source of truth for:
  - which canonical fields a provisioning record has,
  - which user-supplied header names map to them (synonyms),
  - the set of valid values (regions, AZs, services).

Everything here is plain data so the system is trivially extensible:
add a new cloud service or region by editing the dicts below, no code changes.
"""

# --- Canonical fields -------------------------------------------------------
# required: row is invalid without it
# synonyms: alternative header names users commonly use
FIELDS = {
    "name": {
        "required": False,
        "synonyms": ["name", "resource name", "server name", "hostname",
                     "identifier", "id", "label"],
    },
    "service": {
        "required": True,
        "synonyms": ["service", "resource", "resource type", "server type",
                     "type", "kind"],
    },
    "region": {
        "required": True,
        "synonyms": ["region", "aws region", "location", "datacenter",
                     "data center", "geo"],
    },
    "availability_zone": {
        "required": False,
        "synonyms": ["availability zone", "az", "zone", "avail zone"],
    },
    "instance_size": {
        "required": False,
        "synonyms": ["size", "instance size", "instance type", "machine type",
                     "spec", "flavor"],
    },
    "count": {
        "required": False,
        "synonyms": ["count", "quantity", "qty", "number", "instances", "nodes"],
    },
    "environment": {
        "required": False,
        "synonyms": ["environment", "env", "stage", "tier"],
    },
}

# --- Cloud catalog (AWS as the reference provider) --------------------------
# canonical region -> friendly aliases users might type
REGIONS = {
    "us-east-1": ["us-east-1", "n. virginia", "virginia", "us east", "useast1"],
    "us-west-2": ["us-west-2", "oregon", "us west", "uswest2"],
    "eu-west-1": ["eu-west-1", "ireland", "eu west", "euwest1"],
    "eu-central-1": ["eu-central-1", "frankfurt", "eu central"],
    "ap-south-1": ["ap-south-1", "mumbai", "india", "ap south"],
    "ap-southeast-1": ["ap-southeast-1", "singapore", "ap southeast"],
}

# canonical service -> aliases
SERVICES = {
    "ec2": ["ec2", "compute", "vm", "virtual machine", "instance", "server"],
    "rds": ["rds", "database", "db", "postgres", "mysql", "relational database"],
    "s3": ["s3", "bucket", "object storage", "storage"],
    "lambda": ["lambda", "function", "faas", "serverless"],
    "eks": ["eks", "kubernetes", "k8s", "cluster"],
}

# services that meaningfully use a region-scoped AZ
AZ_AWARE_SERVICES = {"ec2", "rds", "eks"}


def azs_for(region: str) -> list[str]:
    """Three standard AZs per region, e.g. us-east-1 -> [us-east-1a/b/c]."""
    return [f"{region}{s}" for s in ("a", "b", "c")]
