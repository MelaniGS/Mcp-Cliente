# 1. Crea el entorno virtual
python -m venv venv

# 2. Activa el entorno virtual
.\venv\Scripts\Activate

# 3. Instalar Dependencias
pip install -r requirements.txt
pip install fastapi uvicorn
#
pip install httpx
pip install "uvicorn[standard]"
pip install bs4
pip install beautifulsoup4
pip install langchain-openai
pip install "langchain>=0.2.0" langchain-community langchain-core


# 4. Configurar el archivo .env
OPENAI_API_KEY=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
MCP_URL=http://localhost:8696/mcp
REDIS_URL=redis://localhost:6379/1

# 5. Iniciar el servidor

# uvicorn main:app --reload --host 0.0.0.0 --port 8082
# uvicorn test_cliente:app --reload --host 0.0.0.0 --port 8082
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8082
python -m uvicorn test_cliente:app --reload --host 0.0.0.0 --port 8082

# 6. Abrir documentacion
http://localhost:8082/cliente-mcp/docs

http://localhost:8082/docs

# levantar redis si no esta:
sudo docker run --name redis_mcp -d -p 6379:6379 redis