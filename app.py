import os

from flask import Flask

try:  # Load a local .env during development; the host sets real env vars.
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

from services.routes import setup_routes

app = Flask(__name__)

setup_routes(app)

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "0") == "1")
