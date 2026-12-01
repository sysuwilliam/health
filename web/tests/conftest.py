import os
import tempfile

os.environ.setdefault("HEALTH_DATA_DIR", tempfile.mkdtemp(prefix="health-test-"))
os.environ["HEALTH_SCHEDULER"] = "0"
os.environ["HEALTH_PASSWORD"] = "testpass"
os.environ["HEALTH_TZ"] = "Asia/Shanghai"
