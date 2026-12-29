"""Launch the IIS HTTP test backend without a console in AppMonitor."""
import os


def main():
    os.environ["ALLOW_INSECURE_HTTP"] = "true"
    os.environ["SESSION_HTTPS_ONLY"] = "false"
    os.environ["APP_URL_PREFIX"] = "/excel-transfer"

    from waitress import serve
    from app import app

    serve(
        app,
        host="127.0.0.1",
        port=15101,
        threads=8,
        url_prefix="/excel-transfer",
    )


if __name__ == "__main__":
    main()
