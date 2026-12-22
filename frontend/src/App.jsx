import { useState, useRef, useEffect } from "react";
import { Room, RoomEvent, Track } from "livekit-client";
import {
  User,
  Phone,
  MapPin,
  Fingerprint,
  Mic,
  MicOff,
  PhoneOff,
  Play,
  RotateCcw,
  Clock,
  Sparkles,
  Download,
  CheckCircle,
  FileText,
  History,
  Lock,
  Send,
  MessageSquare,
} from "lucide-react";

const TOKEN_SERVER_URL =
  import.meta.env.VITE_TOKEN_SERVER_URL || "http://localhost:8000";

const generateUUID = () => {
  return (
    "usr-" +
    Math.random().toString(36).substring(2, 9) +
    "-" +
    Date.now().toString(36)
  );
};

export default function App() {
  const [formData, setFormData] = useState({
    name: "Rahul Sharma",
    mobileNo: "9876543210",
    address: "Flat 402, Silver Oak, Andheri West, Mumbai",
    uuid: generateUUID(),
  });

  // 'form' | 'calling' | 'completed' | 'history'
  const [viewState, setViewState] = useState("form");

  const [room, setRoom] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [messages, setMessages] = useState([]);
  const [textInput, setTextInput] = useState("");
  const [callDuration, setCallDuration] = useState(0);
  const [callError, setCallError] = useState(null);

  const [completedMetadata, setCompletedMetadata] = useState(null);
  const [pastRecords, setPastRecords] = useState([]);
  const [loadingPastRecords, setLoadingPastRecords] = useState(false);

  const timerRef = useRef(null);
  const messagesEndRef = useRef(null);
  const activeCallIdRef = useRef(null);
  const callStartRef = useRef(null);
  const messagesRef = useRef([]);
  const durationRef = useRef(0);

  useEffect(() => {
    messagesRef.current = messages;
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    durationRef.current = callDuration;
  }, [callDuration]);

  useEffect(() => {
    if (isConnected) {
      setCallDuration(0);
      timerRef.current = setInterval(() => {
        setCallDuration((prev) => prev + 1);
      }, 1000);
    } else if (timerRef.current) {
      clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isConnected]);

  const formatTimer = (seconds) => {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
  };

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const regenerateUUID = () => {
    setFormData((prev) => ({ ...prev, uuid: generateUUID() }));
  };

  const fetchPastRecords = async () => {
    setLoadingPastRecords(true);
    try {
      const res = await fetch(`${TOKEN_SERVER_URL}/api/agent6-records`);
      if (res.ok) {
        const data = await res.json();
        setPastRecords([...data].reverse());
      }
    } catch (err) {
      console.error("Failed to load past records:", err);
    } finally {
      setLoadingPastRecords(false);
    }
  };

  const fetchLatestCompletedRecord = async () => {
    const callId = activeCallIdRef.current;
    if (callId) {
      for (let attempt = 0; attempt < 6; attempt++) {
        try {
          const res = await fetch(`${TOKEN_SERVER_URL}/api/records/${callId}`);
          if (res.ok) {
            const record = await res.json();
            if (
              record &&
              record.call_metrics?.disconnect_reason !== "In Progress"
            ) {
              setCompletedMetadata(record);
              return;
            }
          }
        } catch (err) {
          console.error("Polling call record failed:", err);
        }
        await new Promise((r) => setTimeout(r, 500));
      }
    }

    // Fallback: build record from local call state & persist to SQLite DB
    const currentMsgs = messagesRef.current;
    const secs = durationRef.current;
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    const userQueries = currentMsgs
      .filter((msg) => msg.role === "user")
      .map((msg) => msg.text);

    const fallbackRecord = {
      call_id: callId || `local-${Date.now()}`,
      user_metadata: {
        uuid: formData.uuid,
        name: formData.name,
        mobile_no: formData.mobileNo,
        address: formData.address,
      },
      call_metrics: {
        start_time: callStartRef.current || new Date().toLocaleTimeString(),
        end_time: new Date().toLocaleTimeString(),
        duration_seconds: secs,
        duration_formatted: `${m.toString().padStart(2, "0")}m ${s
          .toString()
          .padStart(2, "0")}s`,
        total_messages: currentMsgs.length,
        disconnect_reason: "User Disconnected",
      },
      conversation_analytics: {
        summary:
          currentMsgs.length > 0
            ? `Waanee Ai Bank call with ${formData.name}. Queries: ${
                userQueries.slice(0, 3).join(" | ") || "Voice interaction"
              }`
            : `Call connected with ${formData.name} (${secs}s).`,
        user_intent: "Banking, Loan & Fraud Support",
        sentiment: "Neutral / Inquisitive",
        key_points: userQueries.slice(0, 5),
      },
      transcript: currentMsgs.map((msg) => ({
        role: msg.role === "user" ? "user" : "assistant",
        speaker: msg.role === "user" ? formData.name : "Kaira / Rahul",
        text: msg.text,
        timestamp: msg.timestamp,
      })),
    };

    try {
      await fetch(`${TOKEN_SERVER_URL}/api/records`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fallbackRecord),
      });
    } catch (err) {
      console.error("Failed to save fallback record:", err);
    }
    setCompletedMetadata(fallbackRecord);
  };

  const cleanupAudio = () => {
    document
      .querySelectorAll('[data-agent6-audio="true"]')
      .forEach((el) => el.remove());
  };

  const handleStartCall = async (e) => {
    if (e) e.preventDefault();
    setCallError(null);
    setIsConnecting(true);
    setViewState("calling");
    setMessages([]);
    setCompletedMetadata(null);

    try {
      const params = new URLSearchParams({
        agent: "voice",
        customer_name: formData.name.trim(),
        mobile_no: formData.mobileNo.trim(),
        address: formData.address.trim(),
        uuid_val: formData.uuid.trim(),
      });

      const tokenRes = await fetch(
        `${TOKEN_SERVER_URL}/token?${params.toString()}`
      );
      if (!tokenRes.ok) {
        throw new Error(`Token request failed with status: ${tokenRes.status}`);
      }
      const data = await tokenRes.json();
      activeCallIdRef.current = data.roomName;
      callStartRef.current = new Date().toLocaleTimeString();

      const newRoom = new Room({
        adaptiveStream: true,
        dynacast: true,
      });

      newRoom.on(RoomEvent.TrackSubscribed, (track, publication, participant) => {
        if (track.kind === Track.Kind.Audio) {
          const audioElement = track.attach();
          audioElement.autoplay = true;
          audioElement.setAttribute("data-agent6-audio", "true");
          audioElement.id = `agent6-audio-${participant.identity}`;
          document.body.appendChild(audioElement);
          audioElement.play().catch((err) => {
            console.warn("Audio autoplay warning:", err);
          });
        }
      });

      newRoom.on(RoomEvent.TrackUnsubscribed, (track) => {
        track.detach().forEach((el) => el.remove());
      });

      newRoom.on(RoomEvent.TranscriptionReceived, (segments, participant) => {
        const isUser =
          participant?.identity === newRoom.localParticipant.identity;
        const finalText = segments
          .filter((s) => s.final)
          .map((s) => s.text)
          .join(" ")
          .trim();

        if (!finalText) return;
        setMessages((prev) => {
          const last = prev[prev.length - 1];
          const role = isUser ? "user" : "agent";
          if (last && last.role === role && last.text === finalText) {
            return prev;
          }
          return [
            ...prev,
            {
              id: Date.now() + Math.random(),
              role,
              text: finalText,
              timestamp: new Date().toLocaleTimeString(),
            },
          ];
        });
      });

      newRoom.on(RoomEvent.DataReceived, (payload, participant) => {
        try {
          const text = new TextDecoder().decode(payload);
          const isUser =
            participant?.identity === newRoom.localParticipant.identity;
          if (isUser) return;

          let jsonMsg = null;
          try {
            jsonMsg = JSON.parse(text);
          } catch {
            // ignore non-JSON
          }

          if (jsonMsg?.type === "CALL_METADATA_COMPLETED") {
            setCompletedMetadata(jsonMsg.data);
          }
        } catch (err) {
          console.warn("Data packet parse error:", err);
        }
      });

      newRoom.on(RoomEvent.Disconnected, () => {
        setIsConnected(false);
        setIsConnecting(false);
        setViewState("completed");
        cleanupAudio();
        fetchLatestCompletedRecord();
      });

      await newRoom.connect(data.livekitUrl, data.token);
      await newRoom.localParticipant.setMicrophoneEnabled(true);

      setRoom(newRoom);
      setIsConnected(true);
      setIsConnecting(false);
    } catch (err) {
      console.error("Call connection failed:", err);
      setCallError(err.message || "Failed to connect call");
      setIsConnecting(false);
      setIsConnected(false);
    }
  };

  const toggleMic = async () => {
    if (!room) return;
    const nextState = !isMuted;
    await room.localParticipant.setMicrophoneEnabled(!nextState);
    setIsMuted(nextState);
  };

  const handleSendMessage = async (e) => {
    if (e) e.preventDefault();
    const cleanText = textInput.trim();
    if (!cleanText || !room) return;

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now() + Math.random(),
        role: "user",
        text: cleanText,
        timestamp: new Date().toLocaleTimeString(),
      },
    ]);
    setTextInput("");

    try {
      const payload = new TextEncoder().encode(
        JSON.stringify({ message: cleanText })
      );
      await room.localParticipant.publishData(payload, {
        topic: "lk.chat",
        reliable: true,
      });
    } catch (err) {
      console.error("Failed to send chat message:", err);
    }
  };

  const handleEndCall = async () => {
    cleanupAudio();
    if (room) {
      await room.disconnect();
    }
    setIsConnected(false);
    setViewState("completed");
    fetchLatestCompletedRecord();
  };

  const downloadJSON = (dataObj) => {
    const dataStr =
      "data:text/json;charset=utf-8," +
      encodeURIComponent(JSON.stringify(dataObj, null, 2));
    const dlAnchor = document.createElement("a");
    dlAnchor.setAttribute("href", dataStr);
    dlAnchor.setAttribute(
      "download",
      `call_metadata_${formData.name.replace(/\s+/g, "_")}.json`
    );
    dlAnchor.click();
  };

  return (
    <div className="agent6-page">
      <div className="agent6-modal">
        {/* HEADER */}
        <div className="agent6-header">
          <div className="agent6-header-info">
            <span className="agent6-badge">Waanee Ai Bank • AI Desk</span>
            <h2>Waanee Ai Bank — Kaira &amp; Rahul</h2>
          </div>
        </div>

        {/* NAVIGATION TABS */}
        <div className="agent6-tabs">
          <button
            className={`agent6-tab ${viewState === "form" ? "active" : ""}`}
            onClick={() => setViewState("form")}
            disabled={isConnected || isConnecting}
          >
            <User size={15} /> User Details
          </button>
          <button
            className={`agent6-tab ${viewState === "calling" ? "active" : ""}`}
            onClick={() => setViewState("calling")}
            disabled={!isConnected && !isConnecting}
          >
            <MessageSquare size={15} /> Live Call
          </button>
          <button
            className={`agent6-tab ${viewState === "completed" ? "active" : ""}`}
            onClick={() => setViewState("completed")}
            disabled={!completedMetadata}
          >
            <FileText size={15} /> Call Summary
          </button>
          <button
            className={`agent6-tab ${viewState === "history" ? "active" : ""}`}
            onClick={() => {
              setViewState("history");
              fetchPastRecords();
            }}
          >
            <History size={15} /> History
          </button>
        </div>

        {/* BODY */}
        <div className="agent6-body">
          {/* 1. USER METADATA FORM VIEW */}
          {viewState === "form" && (
            <div className="agent6-form-container">
              <div className="agent6-form-desc">
                <p>
                  Provide customer details below. <strong>Kaira</strong> handles
                  general banking (balance, card block, branch info) and
                  transfers to <strong>Rahul</strong> with full summary for
                  Loans/EMI or High-Priority Fraud cases.
                </p>
              </div>

              <form onSubmit={handleStartCall} className="agent6-form">
                <div className="form-group">
                  <div className="label-row">
                    <label>
                      <Fingerprint size={16} /> User UUID
                    </label>
                    <span className="locked-badge">
                      <Lock size={12} /> Auto-Generated (Non-Changeable)
                    </span>
                  </div>
                  <div className="uuid-locked-container">
                    <input
                      type="text"
                      name="uuid"
                      value={formData.uuid}
                      readOnly
                      disabled
                      className="readonly-input"
                    />
                    <div className="lock-icon-box">
                      <Lock size={16} />
                    </div>
                  </div>
                </div>

                <div className="form-group">
                  <label>
                    <User size={16} /> Full Name
                  </label>
                  <input
                    type="text"
                    name="name"
                    value={formData.name}
                    onChange={handleInputChange}
                    required
                    placeholder="Enter customer's full name"
                  />
                </div>

                <div className="form-group">
                  <label>
                    <Phone size={16} /> Mobile Number
                  </label>
                  <input
                    type="tel"
                    name="mobileNo"
                    value={formData.mobileNo}
                    onChange={handleInputChange}
                    required
                    placeholder="e.g. 9876543210"
                  />
                </div>

                <div className="form-group">
                  <label>
                    <MapPin size={16} /> Address
                  </label>
                  <textarea
                    name="address"
                    value={formData.address}
                    onChange={handleInputChange}
                    required
                    rows={2}
                    placeholder="Enter customer's street, city, state"
                  />
                </div>

                {callError && <div className="agent6-error">{callError}</div>}

                <div className="agent6-form-actions">
                  <button
                    type="submit"
                    className="start-call-btn"
                    disabled={isConnecting}
                  >
                    <Play size={16} />
                    <span>{isConnecting ? "Connecting..." : "Start Call"}</span>
                  </button>
                </div>
              </form>
            </div>
          )}

          {/* 2. ACTIVE CALL VIEW */}
          {viewState === "calling" && (
            <div className="agent6-calling-container">
              <div className="call-status-bar">
                <div className="customer-tag">
                  <User size={15} />
                  <span>{formData.name}</span>
                  <span className="customer-uuid-tag">({formData.uuid})</span>
                </div>
                <div className="call-timer-pill">
                  <Clock size={15} />
                  <span>{formatTimer(callDuration)}</span>
                </div>
              </div>

              <div className="voice-orb-container">
                <div className={`voice-orb ${isConnected ? "active" : "pulsing"}`}>
                  <Mic size={32} />
                </div>
                <p className="orb-status-text">
                  {isConnecting
                    ? "Connecting to assistant..."
                    : isConnected
                    ? "Kaira / Rahul is listening & speaking"
                    : "Call ended"}
                </p>
              </div>

              <div className="agent6-transcript-box">
                <h4>Live Conversation</h4>
                <div className="transcript-messages">
                  {messages.length === 0 ? (
                    <div className="transcript-empty">
                      Connecting... Speak into your microphone or type below.
                    </div>
                  ) : (
                    messages.map((m) => (
                      <div
                        key={m.id}
                        className={`transcript-bubble ${
                          m.role === "user" ? "user" : "agent"
                        }`}
                      >
                        <span className="bubble-role">
                          {m.role === "user" ? formData.name : "Kaira / Rahul"}
                        </span>
                        <p>{m.text}</p>
                        <span className="bubble-time">{m.timestamp}</span>
                      </div>
                    ))
                  )}
                  <div ref={messagesEndRef} />
                </div>
              </div>

              <form onSubmit={handleSendMessage} className="agent6-chat-input-form">
                <input
                  type="text"
                  className="agent6-chat-input"
                  placeholder="Ask about balance, card block, home loan/EMI, or unauthorized transaction..."
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                  disabled={!isConnected}
                />
                <button
                  type="submit"
                  className="agent6-send-btn"
                  disabled={!isConnected || !textInput.trim()}
                  title="Send message"
                >
                  <Send size={18} />
                </button>
              </form>

              <div className="agent6-call-controls">
                <button
                  type="button"
                  className={`mic-control-btn ${isMuted ? "muted" : ""}`}
                  onClick={toggleMic}
                  disabled={!isConnected}
                >
                  {isMuted ? <MicOff size={20} /> : <Mic size={20} />}
                  <span>{isMuted ? "Unmute" : "Mute"}</span>
                </button>

                <button
                  type="button"
                  className="end-call-control-btn"
                  onClick={handleEndCall}
                  disabled={!isConnected && !isConnecting}
                >
                  <PhoneOff size={20} />
                  <span>End Conversation &amp; Get Metadata</span>
                </button>
              </div>
            </div>
          )}

          {/* 3. CALL SUMMARY & METADATA VIEW */}
          {viewState === "completed" && (
            <div className="agent6-completed-container">
              <div className="completed-header-banner">
                <CheckCircle size={28} className="success-icon" />
                <div>
                  <h3>Conversation Completed!</h3>
                  <p>
                    Metadata, duration, and AI conversation summary generated
                    successfully.
                  </p>
                </div>
              </div>

              {completedMetadata ? (
                <div className="metadata-results-grid">
                  <div className="meta-stat-card">
                    <span className="stat-label">Call Duration</span>
                    <span className="stat-value highlight">
                      {completedMetadata.call_metrics?.duration_formatted ||
                        `${callDuration}s`}
                    </span>
                    <span className="stat-sub">
                      (
                      {completedMetadata.call_metrics?.duration_seconds ||
                        callDuration}{" "}
                      seconds)
                    </span>
                  </div>

                  <div className="meta-stat-card">
                    <span className="stat-label">Customer Name</span>
                    <span className="stat-value">
                      {completedMetadata.user_metadata?.name || formData.name}
                    </span>
                    <span className="stat-sub">
                      UUID:{" "}
                      {completedMetadata.user_metadata?.uuid || formData.uuid}
                    </span>
                  </div>

                  <div className="meta-detail-card full-width">
                    <div className="card-title">
                      <Sparkles size={18} />
                      <h4>AI Conversation Summary</h4>
                    </div>
                    <p className="summary-text-box">
                      {completedMetadata.conversation_analytics?.summary ||
                        "Conversation concluded with customer. Details recorded."}
                    </p>
                  </div>

                  <div className="meta-detail-card">
                    <div className="card-title">
                      <User size={18} />
                      <h4>Metadata Sent at Start</h4>
                    </div>
                    <ul className="meta-list">
                      <li>
                        <strong>UUID:</strong>{" "}
                        <code>
                          {completedMetadata.user_metadata?.uuid ||
                            formData.uuid}
                        </code>
                      </li>
                      <li>
                        <strong>Name:</strong>{" "}
                        {completedMetadata.user_metadata?.name || formData.name}
                      </li>
                      <li>
                        <strong>Mobile:</strong>{" "}
                        {completedMetadata.user_metadata?.mobile_no ||
                          formData.mobileNo}
                      </li>
                      <li>
                        <strong>Address:</strong>{" "}
                        {completedMetadata.user_metadata?.address ||
                          formData.address}
                      </li>
                    </ul>
                  </div>

                  <div className="meta-detail-card">
                    <div className="card-title">
                      <Clock size={18} />
                      <h4>Call Session Metrics</h4>
                    </div>
                    <ul className="meta-list">
                      <li>
                        <strong>Start Time:</strong>{" "}
                        {completedMetadata.call_metrics?.start_time ||
                          "Recorded"}
                      </li>
                      <li>
                        <strong>End Time:</strong>{" "}
                        {completedMetadata.call_metrics?.end_time ||
                          new Date().toLocaleTimeString()}
                      </li>
                      <li>
                        <strong>Total Turns:</strong>{" "}
                        {completedMetadata.call_metrics?.total_messages ||
                          messages.length}
                      </li>
                      <li>
                        <strong>Disconnect Reason:</strong>{" "}
                        {completedMetadata.call_metrics?.disconnect_reason ||
                          "Normal Hangup"}
                      </li>
                    </ul>
                  </div>

                  {completedMetadata.transcript &&
                    completedMetadata.transcript.length > 0 && (
                      <div className="meta-detail-card full-width">
                        <div className="card-title">
                          <FileText size={18} />
                          <h4>Recorded Transcript</h4>
                        </div>
                        <div className="meta-transcript-list">
                          {completedMetadata.transcript.map((t, i) => (
                            <div key={i} className="meta-transcript-item">
                              <span className="role">
                                {t.speaker ||
                                  (t.role?.includes("user") ? "User" : "Agent")}
                                :
                              </span>
                              <span className="text">{t.text}</span>
                              <span className="time">{t.timestamp}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                  <div className="completed-actions-bar full-width">
                    <button
                      type="button"
                      className="download-btn"
                      onClick={() => downloadJSON(completedMetadata)}
                    >
                      <Download size={18} />
                      <span>Download Metadata JSON</span>
                    </button>
                    <button
                      type="button"
                      className="new-call-btn"
                      onClick={() => {
                        regenerateUUID();
                        setViewState("form");
                      }}
                    >
                      <RotateCcw size={18} />
                      <span>Start Another Conversation</span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="loading-metadata">
                  <div className="spinner"></div>
                  <p>
                    Processing call duration, calculating summary and compiling
                    metadata...
                  </p>
                </div>
              )}
            </div>
          )}

          {/* 4. PAST RECORDS HISTORY VIEW */}
          {viewState === "history" && (
            <div className="agent6-history-container">
              <div className="history-header">
                <h3>Saved Call Metadata Records</h3>
                <button
                  type="button"
                  className="refresh-history-btn"
                  onClick={fetchPastRecords}
                  disabled={loadingPastRecords}
                >
                  <RotateCcw size={16} /> Refresh
                </button>
              </div>

              {loadingPastRecords ? (
                <div className="loading-metadata">Loading records...</div>
              ) : pastRecords.length === 0 ? (
                <div className="history-empty">
                  No call records yet. Start a conversation to generate your
                  first metadata record!
                </div>
              ) : (
                <div className="history-table-wrapper">
                  <table className="agent6-table">
                    <thead>
                      <tr>
                        <th>UUID</th>
                        <th>Name</th>
                        <th>Mobile</th>
                        <th>Duration</th>
                        <th>Summary</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pastRecords.map((rec, idx) => (
                        <tr key={idx}>
                          <td>
                            <code>
                              {rec.user_metadata?.uuid?.substring(0, 14)}...
                            </code>
                          </td>
                          <td>{rec.user_metadata?.name}</td>
                          <td>{rec.user_metadata?.mobile_no}</td>
                          <td>
                            <span className="duration-tag">
                              {rec.call_metrics?.duration_formatted ||
                                `${rec.call_metrics?.duration_seconds}s`}
                            </span>
                          </td>
                          <td className="summary-cell">
                            {rec.conversation_analytics?.summary?.substring(
                              0,
                              80
                            )}
                            ...
                          </td>
                          <td>
                            <button
                              type="button"
                              className="view-btn"
                              onClick={() => {
                                setCompletedMetadata(rec);
                                setViewState("completed");
                              }}
                            >
                              View Details
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
