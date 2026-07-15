#!/bin/bash
set -e

echo "=== On-Chain AI Agent Setup ==="

# 1. Check Python version
echo ""
echo "Checking Python version..."
python3 --version
PYTHON_VERSION=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
REQUIRED="3.11"
if python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"; then
    echo "Python $PYTHON_VERSION OK (>= 3.11 required)"
else
    echo "ERROR: Python 3.11+ required, found $PYTHON_VERSION"
    exit 1
fi

# 2. Create virtual environment
echo ""
echo "Creating virtual environment..."
python3 -m venv venv
source venv/bin/activate
echo "Virtual environment created and activated"

# 3. Install all dependencies
echo ""
echo "Installing dependencies (this may take a few minutes)..."
pip install --upgrade pip --quiet
pip install -r requirements.txt --quiet
echo "Dependencies installed"

# 4. Create logs directory
mkdir -p logs
echo "Created logs/ directory"

# 5. Copy env file if not exists
echo ""
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from .env.example — IMPORTANT: fill in your keys before running"
else
    echo ".env already exists, skipping copy"
fi

# 6. Initialize SQLite database
echo ""
echo "Initializing SQLite database..."
python3 -c "
import asyncio
import sys
sys.path.insert(0, '.')
from app.database.init_db import init_database
asyncio.run(init_database())
print('Database initialized successfully')
"

# 7. Verify environment
echo ""
echo "Verifying configuration..."
python3 -c "
import sys
sys.path.insert(0, '.')
try:
    from app.config import get_settings
    s = get_settings()
    print(f'  Groq model:        {s.groq_model}')
    print(f'  RPC URL set:       {bool(s.alchemy_rpc_url and \"your_key\" not in s.alchemy_rpc_url)}')
    print(f'  Wallet set:        {bool(s.agent_wallet_address and \"YourTestnet\" not in s.agent_wallet_address)}')
    print(f'  Trade size limit:  {s.max_trade_size_eth} ETH')
    print(f'  Loop interval:     {s.agent_loop_interval_seconds}s')
    print('  Config loaded OK')
except Exception as e:
    print(f'  Config warning: {e}')
    print('  (This is OK if you have not filled in .env yet)')
"

echo ""
echo "=============================================="
echo "  Setup Complete!"
echo "=============================================="
echo ""
echo "Next steps:"
echo ""
echo "  1. Get your FREE keys (no credit card needed):"
echo "     - Groq API:     https://console.groq.com"
echo "     - Alchemy RPC:  https://alchemy.com (create Sepolia app)"
echo "     - Testnet ETH:  https://sepoliafaucet.com"
echo ""
echo "  2. Edit .env with your keys:"
echo "     nano .env"
echo ""
echo "  3. Activate the virtual environment:"
echo "     source venv/bin/activate"
echo ""
echo "  4. Start the agent:"
echo "     uvicorn app.main:app --reload --port 8000"
echo ""
echo "  5. Run tests (all pass with mocked blockchain):"
echo "     pytest tests/ -v"
echo ""
echo "  6. View the API docs:"
echo "     http://localhost:8000/docs"
echo "=============================================="
