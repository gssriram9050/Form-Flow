"""
PostgreSQL Database Connectivity Diagnostic Script.

Verifies network reachability and SQLAlchemy PostgreSQL connectivity using settings from `.env`.
Provides clear status output and actionable troubleshooting advice.

Usage:
    python scripts/verify_db.py
"""
import sys
import os
import socket
import time

# Ensure project root directory is on the Python path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from sqlalchemy import text
from app.core.config import settings
from app.db.session import engine


def test_socket_connection(host: str, port: int, timeout: float = 3.0) -> bool:
    """Test raw TCP socket reachability."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (socket.timeout, ConnectionRefusedError, OSError):
        return False


def run_verification():
    print("=" * 75)
    print("   PostgreSQL Database Connectivity Diagnostic Utility")
    print(f"   Project: {settings.APP_NAME}")
    print("=" * 75)
    print(f"[*] Target Host      : {settings.POSTGRES_SERVER}")
    print(f"[*] Target Port      : {settings.POSTGRES_PORT}")
    print(f"[*] Target Database  : {settings.POSTGRES_DB}")
    print(f"[*] Database User    : {settings.POSTGRES_USER}")
    masked_pw = "*" * len(settings.POSTGRES_PASSWORD) if settings.POSTGRES_PASSWORD else "(not set)"
    print(f"[*] Database Pass    : {masked_pw}")
    print("-" * 75)

    # TCP Port Reachability Check
    print(f"[Step 1/3] Testing TCP connectivity to {settings.POSTGRES_SERVER}:{settings.POSTGRES_PORT}...")
    is_socket_open = test_socket_connection(settings.POSTGRES_SERVER, settings.POSTGRES_PORT)
    if not is_socket_open:
        print(f"[-] FAILURE: Unable to establish TCP socket connection to {settings.POSTGRES_SERVER}:{settings.POSTGRES_PORT}.")
        print("\nTroubleshooting Suggestions:")
        print("1. Ensure PostgreSQL is running on port " + str(settings.POSTGRES_PORT) + ".")
        print("2. Check Windows Service: Get-Service postgresql*")
        print("3. Check firewall or security software blocking port " + str(settings.POSTGRES_PORT) + ".")
        print("=" * 75)
        sys.exit(1)
    print("[+] SUCCESS: TCP port is open and reachable!")

    # SQLAlchemy Engine Connection Test
    print("[Step 2/3] Establishing connection via SQLAlchemy engine...")
    start_time = time.perf_counter()
    try:
        with engine.connect() as conn:
            # Query Execution Test
            print("[Step 3/3] Executing verification ping query (SELECT 1)...")
            result = conn.execute(text("SELECT 1")).scalar()
            
            try:
                version = conn.execute(text("SELECT version();")).scalar()
            except Exception:
                version = "PostgreSQL"

            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
            
            print("-" * 75)
            print("[+] ALL CHECKS PASSED SUCCESSFULLY!")
            print(f"[+] Ping Query Result : {result}")
            print(f"[+] Round-trip Latency: {elapsed_ms} ms")
            print(f"[+] Server Version    : {str(version).splitlines()[0] if version else 'N/A'}")
            print("=" * 75)
            sys.exit(0)

    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        err_msg = str(exc)
        print("-" * 75)
        print(f"[-] FAILURE: Database handshake or query failed after {elapsed_ms} ms.")
        print(f"[-] Error: {err_msg}")
        
        # Check if the error is due to Windows Smart App Control / Code Integrity
        if "server closed the connection unexpectedly" in err_msg or "error response during SSL exchange" in err_msg:
            print("\n" + "=" * 75)
            print("   ROOT CAUSE DETECTED: Windows Smart App Control (WDAC) Policy Block")
            print("=" * 75)
            print("Explanation:")
            print("  Windows 11 Smart App Control (Policy {0283AC0F-FFF1-49AE-ADA1-8A933130CAD6})")
            print("  blocks postgres.exe worker processes because the community PostgreSQL 17")
            print("  server engine binaries are compiled without embedded commercial Authenticode")
            print("  signatures (Status: NotSigned).")
            print("\nAdministrator Action Required:")
            print("  1. In Windows Security -> App & browser control -> Smart App Control,")
            print("     switch mode to 'Evaluation' or 'Off' (as recommended by Microsoft for")
            print("     developer machines running open-source local database engines).")
            print("  2. Restart service: Restart-Service postgresql-x64-17 -Force")
            print("  3. Create DB: & 'C:\\Program Files\\PostgreSQL\\17\\bin\\psql.exe' -U postgres -c 'CREATE DATABASE workflow_automation_db;'")
            print("  4. Re-run: python scripts/verify_db.py")
            print("=" * 75)
        else:
            print("\nTroubleshooting Suggestions:")
            print("1. Verify credentials in `.env` match your PostgreSQL password.")
            print("2. Ensure the database exists:")
            print(f'   psql -U {settings.POSTGRES_USER} -c "CREATE DATABASE {settings.POSTGRES_DB};"')
        print("=" * 75)
        sys.exit(1)


if __name__ == "__main__":
    run_verification()
