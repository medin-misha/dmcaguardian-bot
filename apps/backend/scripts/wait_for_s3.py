"""Wait for the configured S3 bucket to be accessible before starting services."""
import asyncio
import sys
from botocore.exceptions import ClientError
from pathlib import Path

# Executing a script by path puts scripts/, not the application root, on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.modules.file_module.services.s3_client import s3_client


async def wait() -> None:
    for attempt in range(1, 13):
        try:
            async with asyncio.timeout(6), s3_client._client() as client:
                await client.head_bucket(Bucket=settings.s3_bucket)
            print(f"wait_for_s3: bucket ready (attempt {attempt})")
            return
        except Exception as exc:
            if isinstance(exc, ClientError) and exc.response["ResponseMetadata"]["HTTPStatusCode"] in (401, 403):
                sys.exit("wait_for_s3: access denied")
            # Do not print URLs or credential-bearing exception details.
            print(f"wait_for_s3: not ready ({type(exc).__name__}, attempt {attempt}/12)")
            await asyncio.sleep(2)
    print("wait_for_s3: bucket unavailable", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    asyncio.run(wait())
