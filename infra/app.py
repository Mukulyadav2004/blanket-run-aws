import os

import aws_cdk as cdk

from blanketrun_stack import BlanketRunStack

app = cdk.App()
BlanketRunStack(
    app,
    "BlanketRunStack",
    env=cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"), region="ap-south-1"),
)
app.synth()
