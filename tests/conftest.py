"""Keep the test run out of your own settings: the look (Reduce motion) is saved under
the config folder, so point that at a throwaway one before Qt asks for it."""
import os
import tempfile

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="galaxy-flash-test-config-")
