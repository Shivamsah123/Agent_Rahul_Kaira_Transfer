import json
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from livekit import api

from src.db import get_all_call_records, get_call_record, init_db, save_call_record

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env.local")
load_dotenv(".env.local")

init_db()

app = FastAPI(title="Call Transfer Agent Token Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {"message": "Call Transfer Agent Token Server is running"}


@app.get("/token")
async def get_token(
    agent: str = "voice",
    customer_name: str = "Customer",
    customer_id: str = "",
    mobile_no: str = "",
    address: str = "",
    uuid_val: str = "",
):
    final_uuid = (
        uuid_val.strip()
        if uuid_val.strip()
        else (customer_id.strip() if customer_id.strip() else str(uuid.uuid4()))
    )
    clean_name = customer_name.strip() if customer_name.strip() else "Customer"

    room_name = f"kaira-rahul-{uuid.uuid4().hex[:8]}"
    participant_identity = f"user-{final_uuid[:8]}"

    metadata_str = json.dumps({
        "uuid": final_uuid,
        "customer_id": final_uuid,
        "customer_name": clean_name,
        "mobile_no": mobile_no.strip(),
        "address": address.strip(),
    })

    token = (
        api.AccessToken(
            os.getenv("LIVEKIT_API_KEY"),
            os.getenv("LIVEKIT_API_SECRET"),
        )
        .with_identity(participant_identity)
        .with_name(clean_name)
        .with_metadata(metadata_str)
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_room_config(
            api.RoomConfiguration(
                agents=[
                    api.RoomAgentDispatch(
                        agent_name="my-agent",
                    )
                ]
            )
        )
        .to_jwt()
    )

    return {
        "token": token,
        "roomName": room_name,
        "livekitUrl": os.getenv("LIVEKIT_URL"),
        "customerName": clean_name,
        "uuid": final_uuid,
    }


@app.get("/api/agent6-records")
@app.get("/api/records")
async def list_call_records():
    """Retrieve all saved call records from SQLite."""
    return get_all_call_records()


@app.get("/api/records/{call_id}")
async def read_call_record(call_id: str):
    """Retrieve a single call record by call_id."""
    record = get_call_record(call_id)
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


@app.post("/api/records")
async def create_or_update_record(record: dict):
    """Save or update a call record in SQLite."""
    if not record.get("call_id"):
        raise HTTPException(status_code=400, detail="call_id is required")
    save_call_record(record)
    return {"status": "saved", "call_id": record["call_id"]}
