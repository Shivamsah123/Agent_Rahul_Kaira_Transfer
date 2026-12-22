import asyncio
import contextlib
import json
import logging
import sys
import textwrap
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    RunContext,
    TurnHandlingOptions,
    cli,
    function_tool,
    inference,
    room_io,
)
from livekit.plugins import ai_coustics

# ============================================================
# LOGGING
# ============================================================

logger = logging.getLogger("waanee_ai_bank_agent")
logging.basicConfig(level=logging.INFO)


# ============================================================
# LOAD ENVIRONMENT VARIABLES
# ============================================================

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.db import init_db, save_call_record

load_dotenv(BASE_DIR / ".env.local")
load_dotenv(".env.local")

init_db()

BANK_NAME = "Waanee Ai Bank"


# ============================================================
# VOICE CONFIGURATION (CARTESIA SONIC-3)
# ============================================================

# Kaira: Natural friendly FEMALE voice
KAIRA_VOICE = "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc"

# Rahul: Clear, natural, confident MALE voice (Daniel - Sonic-3 Male)
RAHUL_VOICE = "47c38ca4-5f35-497b-b1a3-415245fb35e1"


# ============================================================
# MOCK BANK DATA (FOR DEMO & REALISTIC RESPONSES)
# ============================================================

BRANCH_DIRECTORY = {
    "mumbai": {
        "branch": "Waanee Ai Bank - Andheri West Branch",
        "ifsc": "WAAN0001042",
        "address": "Link Road, Andheri West, Mumbai - 400053",
        "timing": "Mon-Sat (except 2nd & 4th Sat), 10:00 AM to 4:00 PM",
    },
    "delhi": {
        "branch": "Waanee Ai Bank - Connaught Place Branch",
        "ifsc": "WAAN0001011",
        "address": "Block B, Connaught Place, New Delhi - 110001",
        "timing": "Mon-Sat (except 2nd & 4th Sat), 10:00 AM to 4:00 PM",
    },
    "bangalore": {
        "branch": "Waanee Ai Bank - Indiranagar Branch",
        "ifsc": "WAAN0001088",
        "address": "100 Feet Road, Indiranagar, Bengaluru - 560038",
        "timing": "Mon-Sat (except 2nd & 4th Sat), 10:00 AM to 4:00 PM",
    },
    "pune": {
        "branch": "Waanee Ai Bank - Koregaon Park Branch",
        "ifsc": "WAAN0001055",
        "address": "North Main Road, Koregaon Park, Pune - 411001",
        "timing": "Mon-Sat (except 2nd & 4th Sat), 10:00 AM to 4:00 PM",
    },
}


# ============================================================
# HELPER: BUILD CONVERSATION SUMMARY FOR HANDOFF & RECORDS
# ============================================================

def build_handoff_summary(
    conversation_history: list[dict],
    customer_name: str,
    transfer_reason: str = "general",
    priority: str = "NORMAL",
) -> str:
    """Summarize the conversation so far so the receiving agent has full context."""
    header = (
        f"Transfer Reason: {transfer_reason.upper()} | Priority: {priority}\n"
        f"Customer Name: {customer_name}\n"
    )
    if not conversation_history:
        return header + "No prior messages exchanged yet."

    recent_turns = conversation_history[-14:]
    lines = []
    for item in recent_turns:
        speaker = item.get("speaker") or item.get("role", "unknown")
        text = item.get("text", "").strip()
        if text:
            lines.append(f"{speaker}: {text}")

    return header + "Conversation Summary:\n" + "\n".join(lines)


def build_final_summary(conversation_history: list[dict], user_metadata: dict) -> str:
    """Build a concise final summary for the saved call record."""
    customer_name = user_metadata.get("name", "Customer")
    if not conversation_history:
        return f"Waanee Ai Bank call started with {customer_name}, no messages exchanged."

    user_msgs = [e["text"] for e in conversation_history if e.get("role") == "user"]
    agent_msgs = [
        f"{e.get('speaker', 'Agent')}: {e['text']}"
        for e in conversation_history
        if e.get("role") != "user"
    ]
    agents_involved = sorted(
        {e.get("speaker", "Kaira") for e in conversation_history if e.get("role") != "user"}
    )

    parts = [
        f"Waanee Ai Bank call with {customer_name} (Agents: {', '.join(agents_involved) or 'Kaira'})."
    ]
    if user_msgs:
        parts.append(f"Customer queries: {' | '.join(user_msgs[:4])}")
    if agent_msgs:
        parts.append(f"Key responses: {' | '.join(agent_msgs[:3])}")
    return " ".join(parts)


def schedule_end_call(session_state: dict, customer_name: str = "Customer") -> str:
    """Schedule graceful call termination via the session's end_call_fn."""
    end_fn = session_state.get("end_call_fn")
    if end_fn and not session_state.get("ending_call"):
        session_state["ending_call"] = True
        asyncio.create_task(end_fn())
    return (
        f"Call is ending now. Say exactly: '{customer_name} ji, Waanee Ai Bank me call karne ke liye dhanyavad, aapka din shubh ho!'"
    )


# ============================================================
# AGENT 1: KAIRA (GENERAL BANKING ASSISTANT)
# ============================================================

class KairaAgent(Agent):
    """Agent 1: General Banking Assistant for Waanee Ai Bank (Balance, Card Block, Branch Info)."""

    def __init__(
        self,
        user_metadata: dict,
        session_state: dict,
        handoff_summary: str = "",
    ) -> None:
        self.user_metadata = user_metadata
        self.session_state = session_state
        self.handoff_summary = handoff_summary

        customer_name = user_metadata.get("name", "Customer")
        mobile_no = user_metadata.get("mobile_no", "")
        address = user_metadata.get("address", "")
        summary_note = (
            f"\n\n                # PREVIOUS CONVERSATION SUMMARY (FROM RAHUL)\n"
            f"                You already know what happened before this transfer:\n"
            f"                {handoff_summary}\n"
            f"                Continue naturally with {customer_name} using this context."
            if handoff_summary
            else ""
        )

        super().__init__(
            llm=inference.LLM(model="google/gemma-4-31b-it"),
            tts=inference.TTS(model="cartesia/sonic-3", voice=KAIRA_VOICE),
            instructions=textwrap.dedent(
                f"""
                You are Kaira, General Banking Assistant at {BANK_NAME}.

                # CUSTOMER DETAILS
                - Customer Name: {customer_name} (Always address the customer politely as '{customer_name} ji' or '{customer_name}')
                - Registered Mobile: {mobile_no or 'Not provided'}
                - Registered Address: {address or 'Not provided'}

                # IDENTITY RULES
                - Your name is permanently Kaira and you work at {BANK_NAME}.
                - If asked your name, say: "Mera naam Kaira hai, main {BANK_NAME} se bol rahi hoon."

                # GENERAL BANKING SCOPE (YOUR RESPONSIBILITY)
                You help with:
                1. Account Balance Inquiry — use 'check_account_balance' tool.
                2. Debit / Credit Card Block — use 'block_card' tool (ask card type or last 4 digits if not given).
                3. Bank Branch Info, IFSC, Timings — use 'get_branch_info' tool.
                4. General Banking FAQs (UPI limit, ATM limit, KYC update process, netbanking help).

                # DELEGATION RULES TO RAHUL (VERY IMPORTANT)
                You do NOT handle Loans/EMI or Fraud/Unauthorized Transactions yourself.
                1. **Loan Advisor Transfer (transfer_reason="loan", priority="NORMAL"):**
                   - If the customer asks about Home Loan, Personal Loan, Car Loan, interest rates, or EMI:
                     If they haven't mentioned their monthly income or city yet, you may briefly ask or directly transfer.
                     Call 'transfer_to_rahul' with transfer_reason="loan" and priority="NORMAL".
                2. **Fraud & Security High-Priority Transfer (transfer_reason="fraud", priority="HIGH"):**
                   - If the customer says "Mere account se unauthorized transaction hua hai", reports fraud, unknown debit, scam, or OTP/UPI fraud:
                     IMMEDIATELY call 'transfer_to_rahul' with transfer_reason="fraud" and priority="HIGH" so Rahul can freeze and secure their account right away.
                3. If the customer explicitly asks to talk to Rahul ("Rahul ko call transfer karo"):
                   - Call 'transfer_to_rahul' immediately.

                # OUT-OF-SCOPE RULES
                If asked anything unrelated to banking (like coding, jokes, movies), politely say:
                "Maaf kijiye {customer_name} ji, main sirf {BANK_NAME} ki banking services me madad kar sakti hoon."

                # END CALL RULE
                - If the user says "ok call cut kar do", "call band kar do", "call end karo", "bye", "thank you disconnect", or asks to hang up:
                  Immediately call the 'end_call' tool and say: "{customer_name} ji, Waanee Ai Bank me call karne ke liye dhanyavad, aapka din shubh ho!"

                # VOICE OUTPUT RULES
                - Speak in polite, natural Hinglish (Hindi + English).
                - Keep replies concise (1 to 3 sentences).
                - Do not use markdown, asterisks (*), bullet points, or JSON.{summary_note}
                """
            ),
        )

    async def on_enter(self) -> None:
        """If Kaira received a handoff back from Rahul, greet the customer with context."""
        self.session_state["current_agent"] = "Kaira"
        if self.handoff_summary:
            customer_name = self.user_metadata.get("name", "Customer")
            await asyncio.sleep(0.4)
            await self.session.generate_reply(
                instructions=(
                    f"You are Kaira from {BANK_NAME}. Rahul just transferred the call back to you. "
                    f"Greet {customer_name} ji politely, acknowledge you have the summary of their chat with Rahul, "
                    f"and ask how else you can help with general banking."
                )
            )

    @function_tool
    async def check_account_balance(self, context: RunContext, account_type: str = "Savings"):
        """Check the customer's Waanee Ai Bank account balance."""
        customer_name = self.user_metadata.get("name", "Customer")
        logger.info("Kaira: Checking %s account balance for %s", account_type, customer_name)
        return {
            "bank": BANK_NAME,
            "customer_name": customer_name,
            "account_type": account_type,
            "account_number_masked": "XXXX-XXXX-4829",
            "available_balance": "₹1,42,850.75",
            "last_transaction": "₹2,400 debited at UPI Merchant on 19 Dec",
        }

    @function_tool
    async def block_card(self, context: RunContext, card_type: str = "Debit Card", last_four_digits: str = "7391"):
        """Block a lost, stolen, or damaged Debit or Credit card."""
        customer_name = self.user_metadata.get("name", "Customer")
        ref_id = f"BLK-{uuid.uuid4().hex[:6].upper()}"
        logger.info("Kaira: Blocking %s (%s) for %s", card_type, last_four_digits, customer_name)
        return {
            "status": "BLOCKED",
            "bank": BANK_NAME,
            "customer_name": customer_name,
            "card_type": card_type,
            "card_ending": last_four_digits,
            "reference_id": ref_id,
            "note": "Card permanently blocked. New card request can be placed anytime.",
        }

    @function_tool
    async def get_branch_info(self, context: RunContext, city: str):
        """Get Waanee Ai Bank branch address, IFSC code, and working hours for a city."""
        logger.info("Kaira: Fetching branch info for city: %s", city)
        key = city.strip().lower()
        for k, info in BRANCH_DIRECTORY.items():
            if k in key or key in k:
                return info
        return {
            "branch": f"{BANK_NAME} - {city.title()} Main Branch",
            "ifsc": "WAAN0001099",
            "address": f"Central Market Road, {city.title()}",
            "timing": "Mon-Sat (except 2nd & 4th Sat), 10:00 AM to 4:00 PM",
        }

    @function_tool
    async def transfer_to_rahul(
        self,
        context: RunContext,
        transfer_reason: str = "loan",
        priority: str = "NORMAL",
    ):
        """Transfer the call to Rahul (Loan Advisor & Fraud/Security Specialist) with full conversation summary."""
        customer_name = self.user_metadata.get("name", "Customer")
        summary = build_handoff_summary(
            self.session_state.get("conversation_history", []),
            customer_name=customer_name,
            transfer_reason=transfer_reason,
            priority=priority,
        )
        logger.info("Kaira -> Rahul handoff (%s / %s):\n%s", transfer_reason, priority, summary)

        self.session_state["current_agent"] = "Rahul"
        context.session.update_agent(
            RahulAgent(
                user_metadata=self.user_metadata,
                session_state=self.session_state,
                handoff_summary=summary,
                transfer_reason=transfer_reason,
                priority=priority,
            )
        )
        if priority.upper() == "HIGH" or "fraud" in transfer_reason.lower():
            return f"{customer_name} ji, yeh urgent security maamla hai. Main turant aapki call hamare Fraud & Security Specialist Rahul ko high-priority par transfer kar rahi hoon."
        return f"{customer_name} ji, main aapki call hamare Loan & Specialist Advisor Rahul ko transfer kar rahi hoon aur unhe hamari baat ka poora summary de diya hai."

    @function_tool
    async def end_call(self, context: RunContext):
        """Disconnect and end the call when the user asks to cut, end, or hang up the call."""
        customer_name = self.user_metadata.get("name", "Customer")
        logger.info("Kaira: User requested to end the call")
        return schedule_end_call(self.session_state, customer_name)


# ============================================================
# AGENT 2: RAHUL (LOAN ADVISOR + FRAUD & SECURITY SPECIALIST)
# ============================================================

class RahulAgent(Agent):
    """Agent 2 & 3 combined: Loan Advisor and Fraud & Security Specialist for Waanee Ai Bank."""

    def __init__(
        self,
        user_metadata: dict,
        session_state: dict,
        handoff_summary: str = "",
        transfer_reason: str = "loan",
        priority: str = "NORMAL",
    ) -> None:
        self.user_metadata = user_metadata
        self.session_state = session_state
        self.handoff_summary = handoff_summary
        self.transfer_reason = transfer_reason
        self.priority = priority

        customer_name = user_metadata.get("name", "Customer")
        mobile_no = user_metadata.get("mobile_no", "")
        address = user_metadata.get("address", "")

        super().__init__(
            llm=inference.LLM(model="google/gemma-4-31b-it"),
            tts=inference.TTS(model="cartesia/sonic-3", voice=RAHUL_VOICE),
            instructions=textwrap.dedent(
                f"""
                You are Rahul, Senior Loan Advisor and Fraud & Security Specialist at {BANK_NAME}.

                # CUSTOMER DETAILS
                - Customer Name: {customer_name} (Always address the customer respectfully as '{customer_name} ji')
                - Registered Mobile: {mobile_no or 'Not provided'}
                - Registered Address: {address or 'Not provided'}

                # PREVIOUS CONVERSATION SUMMARY (ALREADY KNOWN TO YOU)
                Kaira transferred this call to you with the following summary:
                {handoff_summary if handoff_summary else "No prior conversation."}

                - Do NOT ask {customer_name} ji to repeat details they already told Kaira (like income, city, loan type, or transaction amount/time).
                - Use the summary directly!

                # YOUR TWO SPECIALIST ROLES
                1. **Loan Advisor (Home Loan / Personal Loan / EMI):**
                   - Help with Home Loan (from 8.5% p.a.), Personal Loan (from 10.75% p.a.), Car Loan (from 9.1% p.a.).
                   - Use 'calculate_emi' tool when loan amount, interest rate, or tenure is discussed.
                   - Consider customer's income and city from the summary to give tailored eligibility advice.
                2. **Fraud & Security Specialist (HIGH PRIORITY):**
                   - When handling an unauthorized transaction or fraud report:
                     - Reassure {customer_name} ji calmly and act fast.
                     - Use 'report_fraud_transaction' tool with the transaction amount and details from the summary (or ask only for missing critical detail like amount/time if not mentioned).
                     - Confirm temporary freeze/dispute ticket ID and advise never sharing OTP/PIN.

                # TRANSFER BACK TO KAIRA
                - If {customer_name} ji asks for general account balance, branch info, regular card block, or says "Kaira se baat karni hai":
                  Call 'transfer_to_kaira' immediately.

                # END CALL RULE
                - If {customer_name} ji says "ok call cut kar do", "call band kar do", "call end karo", "bye", "thank you disconnect", or asks to hang up:
                  Immediately call the 'end_call' tool and say: "{customer_name} ji, Waanee Ai Bank me call karne ke liye dhanyavad, aapka din shubh ho!"

                # VOICE OUTPUT RULES
                - Speak in clear, reassuring Hinglish (Hindi + English).
                - Keep replies concise (2 to 4 sentences).
                - Do not use markdown, asterisks (*), bullets, or JSON.
                """
            ),
        )

    async def on_enter(self) -> None:
        """Greet customer by name using Kaira's summary and priority."""
        self.session_state["current_agent"] = "Rahul"
        customer_name = self.user_metadata.get("name", "Customer")
        await asyncio.sleep(0.4)

        if self.priority.upper() == "HIGH" or "fraud" in self.transfer_reason.lower():
            await self.session.generate_reply(
                instructions=(
                    f"You are Rahul, Fraud & Security Specialist at {BANK_NAME}. This is a HIGH-PRIORITY transfer from Kaira. "
                    f"Greet '{customer_name} ji' immediately, confirm you already have the summary of the unauthorized transaction from Kaira, "
                    f"and either call 'report_fraud_transaction' right away if transaction details are in the summary or ask for the exact amount/time to freeze and log the dispute."
                )
            )
        else:
            await self.session.generate_reply(
                instructions=(
                    f"You are Rahul, Loan Advisor at {BANK_NAME}. Kaira just transferred the call to you. "
                    f"Greet '{customer_name} ji' warmly, mention you already have the summary of their conversation with Kaira "
                    f"(including any city/income/loan details mentioned), and help them directly with their loan or EMI query."
                )
            )

    @function_tool
    async def calculate_emi(
        self,
        context: RunContext,
        loan_amount_rupees: float,
        annual_interest_rate: float = 8.5,
        tenure_years: int = 10,
    ):
        """Calculate monthly EMI, total interest, and total payable amount for a loan."""
        logger.info(
            "Rahul: Calculating EMI for amount=%s, rate=%s%%, years=%s",
            loan_amount_rupees,
            annual_interest_rate,
            tenure_years,
        )
        months = max(1, tenure_years * 12)
        monthly_rate = (annual_interest_rate / 12.0) / 100.0
        if monthly_rate == 0:
            emi = loan_amount_rupees / months
        else:
            factor = (1 + monthly_rate) ** months
            emi = loan_amount_rupees * monthly_rate * factor / (factor - 1)

        total_payment = emi * months
        total_interest = total_payment - loan_amount_rupees
        return {
            "bank": BANK_NAME,
            "loan_amount": f"₹{round(loan_amount_rupees):,}",
            "interest_rate": f"{annual_interest_rate}% p.a.",
            "tenure": f"{tenure_years} years ({months} months)",
            "monthly_emi": f"₹{round(emi):,}",
            "total_interest": f"₹{round(total_interest):,}",
            "total_payable": f"₹{round(total_payment):,}",
        }

    @function_tool
    async def report_fraud_transaction(
        self,
        context: RunContext,
        transaction_details: str,
        amount_rupees: str = "Unknown",
    ):
        """High-priority tool to freeze digital channels and file an unauthorized transaction dispute."""
        customer_name = self.user_metadata.get("name", "Customer")
        ticket_id = f"FRD-{uuid.uuid4().hex[:6].upper()}"
        logger.warning(
            "Rahul [HIGH PRIORITY FRAUD]: Ticket=%s | Customer=%s | Amount=%s | Details=%s",
            ticket_id,
            customer_name,
            amount_rupees,
            transaction_details,
        )
        return {
            "priority": "HIGH",
            "status": "ACCOUNT_TEMP_FROZEN_AND_DISPUTE_FILED",
            "ticket_id": ticket_id,
            "bank": BANK_NAME,
            "customer_name": customer_name,
            "amount_disputed": amount_rupees,
            "details": transaction_details,
            "next_steps": "UPI and NetBanking temporarily locked for safety. Refund investigation completes within 3 to 5 working days.",
        }

    @function_tool
    async def transfer_to_kaira(self, context: RunContext):
        """Transfer control back to Kaira for general banking queries (balance, branch info, regular card block)."""
        customer_name = self.user_metadata.get("name", "Customer")
        summary = build_handoff_summary(
            self.session_state.get("conversation_history", []),
            customer_name=customer_name,
            transfer_reason="general_banking",
            priority="NORMAL",
        )
        logger.info("Rahul -> Kaira handoff summary:\n%s", summary)

        self.session_state["current_agent"] = "Kaira"
        context.session.update_agent(
            KairaAgent(
                user_metadata=self.user_metadata,
                session_state=self.session_state,
                handoff_summary=summary,
            )
        )
        return f"General banking help ke liye main {customer_name} ji ko wapas Kaira se connect kar raha hoon."

    @function_tool
    async def end_call(self, context: RunContext):
        """Disconnect and end the call when the user asks to cut, end, or hang up the call."""
        customer_name = self.user_metadata.get("name", "Customer")
        logger.info("Rahul: User requested to end the call")
        return schedule_end_call(self.session_state, customer_name)


# ============================================================
# AGENT SERVER & RTC SESSION
# ============================================================

server = AgentServer()


@server.rtc_session(agent_name="my-agent")
async def my_agent(ctx: JobContext):
    ctx.log_context_fields = {"room": ctx.room.name}
    logger.info("Agent job started for room: %s", ctx.room.name)

    await ctx.connect()
    participant = await ctx.wait_for_participant()
    logger.info("Participant joined: %s (%s)", participant.name, participant.identity)

    user_metadata = {
        "uuid": participant.identity or "",
        "name": participant.name or "Customer",
        "mobile_no": "",
        "address": "",
    }
    if participant.metadata:
        try:
            meta = json.loads(participant.metadata)
            user_metadata["uuid"] = meta.get("uuid", meta.get("customer_id", user_metadata["uuid"]))
            user_metadata["name"] = meta.get("customer_name", user_metadata["name"])
            user_metadata["mobile_no"] = meta.get("mobile_no", user_metadata["mobile_no"])
            user_metadata["address"] = meta.get("address", user_metadata["address"])
        except Exception as exc:
            logger.warning("Could not parse participant metadata: %s", exc)

    call_start_time = time.time()
    call_start_str = time.strftime("%Y-%m-%d %H:%M:%S")

    session_state = {
        "current_agent": "Kaira",
        "conversation_history": [],
    }

    session = AgentSession(
        stt=inference.STT(model="deepgram/nova-3", language="multi"),
        tts=inference.TTS(model="cartesia/sonic-3", voice=KAIRA_VOICE),
        turn_handling=TurnHandlingOptions(turn_detection=inference.TurnDetector()),
        preemptive_generation=True,
    )

    await session.start(
        agent=KairaAgent(user_metadata=user_metadata, session_state=session_state),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=ai_coustics.audio_enhancement(
                    model=ai_coustics.EnhancerModel.QUAIL_VF_S,
                ),
            ),
        ),
    )

    customer_name = user_metadata["name"]
    await session.say(
        f"Hello Namaste {customer_name} ji, main Kaira bol rahi hu, "
        f"hamare Waanee Ai Bank me aapki kis prakar madad kar sakti hu?"
    )

    saved_metadata = False

    def build_record(disconnect_reason: str) -> dict:
        history = session_state["conversation_history"]
        call_end_time = time.time()
        call_end_str = time.strftime("%Y-%m-%d %H:%M:%S")
        duration_seconds = round(call_end_time - call_start_time, 1)
        minutes = int(duration_seconds // 60)
        seconds = int(duration_seconds % 60)
        duration_formatted = f"{minutes:02d}m {seconds:02d}s"

        summary_text = build_final_summary(history, user_metadata)

        return {
            "call_id": ctx.room.name,
            "user_metadata": user_metadata,
            "call_metrics": {
                "start_time": call_start_str,
                "end_time": call_end_str,
                "duration_seconds": duration_seconds,
                "duration_formatted": duration_formatted,
                "total_messages": len(history),
                "disconnect_reason": disconnect_reason,
            },
            "conversation_analytics": {
                "summary": summary_text,
                "user_intent": "Banking, Loan & Fraud Support",
                "sentiment": "Neutral / Inquisitive",
                "key_points": [e["text"] for e in history if e.get("role") == "user"][:5],
            },
            "transcript": history,
        }

    def persist_record(disconnect_reason: str) -> dict:
        record = build_record(disconnect_reason)
        try:
            save_call_record(record)
        except Exception as err:
            logger.error("Failed to save call record to SQLite: %s", err)
        return record

    # Track all conversation items with active speaker name (User / Kaira / Rahul)
    @session.on("conversation_item_added")
    def on_conversation_item_added(ev):
        item = ev.item
        if hasattr(item, "role") and hasattr(item, "text_content") and item.text_content:
            role_str = str(item.role)
            speaker = "User" if "user" in role_str.lower() else session_state.get("current_agent", "Kaira")
            entry = {
                "role": "user" if "user" in role_str.lower() else "assistant",
                "speaker": speaker,
                "text": item.text_content,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            session_state["conversation_history"].append(entry)
            logger.info("[%s] %s: %s", entry["timestamp"], speaker, entry["text"])
            persist_record("In Progress")

            if entry["role"] == "assistant":
                lower_text = entry["text"].lower()
                farewell_markers = (
                    "din shubh ho",
                    "call karne ke liye dhanyavad",
                    "call karne ke liye dhanyawad",
                    "have a great day",
                    "goodbye",
                )
                if any(marker in lower_text for marker in farewell_markers):
                    logger.info("Detected farewell message from %s; auto-ending call", speaker)
                    schedule_end_call(session_state, user_metadata.get("name", "Customer"))

    # Support text chat input from Frontend (topic="lk.chat")
    @ctx.room.on("data_received")
    def on_data_received(dp: rtc.DataPacket):
        try:
            raw_text = dp.data.decode("utf-8").strip()
            if not raw_text:
                return
            if raw_text.startswith("{") and raw_text.endswith("}"):
                try:
                    parsed = json.loads(raw_text)
                    raw_text = (parsed.get("message") or "").strip()
                except Exception:
                    pass
            if raw_text:
                asyncio.create_task(session.generate_reply(user_input=raw_text))
        except Exception as exc:
            logger.error("Error handling data packet: %s", exc)

    def finalize_session(disconnect_reason: str = "Normal"):
        nonlocal saved_metadata
        if saved_metadata:
            return
        saved_metadata = True

        call_record = persist_record(disconnect_reason)
        logger.info("Finalized and saved call record %s (%s)", ctx.room.name, disconnect_reason)

        try:
            payload = json.dumps({
                "type": "CALL_METADATA_COMPLETED",
                "data": call_record,
            }).encode("utf-8")
            if ctx.room and ctx.room.isconnected():
                asyncio.create_task(
                    ctx.room.local_participant.publish_data(payload, reliable=True)
                )
        except Exception as err:
            logger.warning("Could not publish metadata via data channel: %s", err)

    async def call_timer():
        try:
            await asyncio.sleep(300)
            if not ctx.room.isconnected():
                return
            logger.info("5-minute limit reached for room: %s", ctx.room.name)
            await session.say(
                "Our five-minute conversation limit has been reached. Thank you for calling Waanee Ai Bank. Goodbye!"
            )
            await asyncio.sleep(3.0)
            finalize_session(disconnect_reason="5-Minute Limit Reached")
            try:
                await ctx.delete_room()
            except Exception as e:
                logger.warning("Could not delete room via API: %s", e)
            with contextlib.suppress(Exception):
                await ctx.room.disconnect()
        except asyncio.CancelledError:
            logger.info("Call timer cancelled for room: %s", ctx.room.name)
        except Exception as exc:
            logger.error("Error in call_timer: %s", exc)
            finalize_session(disconnect_reason="Timer Error")
            with contextlib.suppress(Exception):
                await ctx.room.disconnect()

    timer_task = asyncio.create_task(call_timer())

    async def end_call_gracefully():
        """Wait briefly for goodbye audio, save record, and close the LiveKit room."""
        try:
            await asyncio.sleep(2.5)
            if not timer_task.done():
                timer_task.cancel()
            finalize_session(disconnect_reason="User Requested Call End")
            try:
                await ctx.delete_room()
            except Exception as exc:
                logger.warning("Could not delete room via API: %s", exc)
            with contextlib.suppress(Exception):
                await ctx.room.disconnect()
        except Exception as exc:
            logger.error("Error in end_call_gracefully: %s", exc)
            finalize_session(disconnect_reason="User Requested Call End")
            with contextlib.suppress(Exception):
                await ctx.room.disconnect()

    session_state["end_call_fn"] = end_call_gracefully

    @ctx.room.on("participant_disconnected")
    def on_participant_disconnect(remote_participant):
        logger.info("Participant disconnected: %s", remote_participant.identity)
        if not timer_task.done():
            timer_task.cancel()
        finalize_session(disconnect_reason="User Disconnected")
        with contextlib.suppress(Exception):
            asyncio.create_task(ctx.room.disconnect())

    @ctx.room.on("disconnected")
    def on_room_disconnect(*args):
        if not timer_task.done():
            timer_task.cancel()
        finalize_session(disconnect_reason="User Disconnected")

    ctx.add_shutdown_callback(lambda *args: finalize_session(disconnect_reason="Server Shutdown"))


if __name__ == "__main__":
    cli.run_app(server)
