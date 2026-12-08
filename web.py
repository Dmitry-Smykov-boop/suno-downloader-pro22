import sys
import os

# Robust path setup for Render deployment
# Render runs from /opt/render/project/src/

# Get the directory where this script is located
script_dir = os.path.dirname(os.path.abspath(__file__))
print(f"Script directory: {script_dir}")

# Add the script directory to path
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

# Also add parent directory (in case app/ is at root level)
parent_dir = os.path.dirname(script_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Remove any cached app modules that might conflict
for mod in list(sys.modules.keys()):
    if 'app' in mod:
        del sys.modules[mod]

# Now import
from app.main import app

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    print(f"Starting server on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port)