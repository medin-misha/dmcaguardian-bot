"""Create the configured bucket with temporary scoped bootstrap credentials.

Run inside a backend image attached to the infra Docker network, with credentials
provided via a private env file; never pass them as command-line arguments.
"""
import asyncio
import os

import aiobotocore.session
from botocore.config import Config
from botocore.exceptions import ClientError


async def main():
    bucket = os.environ["s3_bucket"]
    async with aiobotocore.session.get_session().create_client(
        "s3", endpoint_url="http://s3-proxy:8333",
        aws_access_key_id=os.environ["BOOTSTRAP_ACCESS_KEY"],
        aws_secret_access_key=os.environ["BOOTSTRAP_SECRET_KEY"],
        config=Config(s3={"addressing_style": "path"},
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required"),
    ) as client:
        try:
            await client.head_bucket(Bucket=bucket)
            print("Bucket already exists")
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
            await client.create_bucket(Bucket=bucket)
            print("Bucket created")
        await client.head_bucket(Bucket=bucket)


try:
    asyncio.run(main())
except ClientError as exc:
    raise SystemExit(f"Bucket bootstrap refused: HTTP {exc.response['ResponseMetadata']['HTTPStatusCode']}") from None
except Exception as exc:
    raise SystemExit(f"Bucket bootstrap unavailable: {type(exc).__name__}") from None
