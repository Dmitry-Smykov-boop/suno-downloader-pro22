"""Entry point for Render deployment."""
import sys
import os

# Add project root to path so we can import the app package
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import the FastAPI application from the app package
from app.main import app

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)