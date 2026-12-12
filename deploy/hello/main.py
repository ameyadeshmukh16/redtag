from fastapi import FastAPI

app = FastAPI(title="RedTag hello")


@app.get("/")
def root():
    return {"app": "redtag", "status": "hello from BoxLite", "note": "S6 spike"}
