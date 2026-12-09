"""Independent CLI-01 E9-F07-F09 INT-040/041 verification and exact-byte export."""
import base64
import hashlib
import json

from engineering.test_runner.workflow_cli import api, verified_result
from engineering.test_runner.report_registry import build_entry, verify_archived
from engineering.test_runner.artifact_passport import plan_passport
from engineering.test_runner.report_manager import canonical_bytes

CASES = (
    ("MTR-INT-040", 48251861339, 16259526164, 16258613282,
     "1e0585fd5398f79d85a412acb9c8f6a299d48494c88f6b1c45a5fdc1672d7095",
     "d12ab0a4392a7064d0a6aa6fae0e08eb28ca98ce41fa4f150b99897b6f4425c2",
     "0448e9f6766df81a4c1f200c1ca076a0807fd68f", "f647cfaf6a8efd7546b98b1da6d06703262584b8", "FAILED"),
    ("MTR-INT-041", 48253442618, 16259093595, 16258774564,
     "560f61f1ddfd7f394d1ad5cec5f310cfe8e79f4171f51d83466d2d1457c97b9c",
     "34daf179e9efcd90db0758436fcb7e9f2d6a2181ac6da057c7f1ac06d1e53136",
     "766c2f47488289bd060aea673c94e3162b7902fa", "4664f8512d853e970362dfa155462648889009b2", "PASSED"),
)
