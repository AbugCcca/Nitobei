from fastapi import FastAPI 

app = FastAPI(title="Nitobei API")

@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "nitobei",
    }