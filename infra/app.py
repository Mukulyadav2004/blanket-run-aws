import os

import aws_cdk as cdk

from blanketrun_stack import BlanketRunStack  # also puts backend/ on the path

# isort: split
from blanketrun.common.topology import DEFAULT_REGION

app = cdk.App()
BlanketRunStack(
    app,
    "BlanketRunStack",
    env=cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"), region=os.getenv("REGION") or DEFAULT_REGION),
)
app.synth()
