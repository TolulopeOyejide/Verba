const micButton = document.getElementById("micButton");
const statusPill = document.getElementById("statusPill");
const statusText = document.getElementById("statusText");
const stageHint = document.getElementById("stageHint");
const transcript = document.getElementById("transcript");
const transcriptEmpty = document.getElementById("transcriptEmpty");
const composerForm = document.getElementById("composerForm");
const textInput = document.getElementById("textInput");
const playback = document.getElementById("playback");

let mediaRecorder = null;
let audioChunks = [];
let isRecording = false;
let history = []; // rolling chat history sent to /api/chat

function setStatus(state, label) {
  statusPill.dataset.state = state;
  statusText.textContent = label;
}

function addBubble(role, text) {
  transcriptEmpty.style.display = "none";
  const bubble = document.createElement("div");
  bubble.className = `bubble bubble--${role}`;
  bubble.textContent = text;
  transcript.appendChild(bubble);
  transcript.scrollTop = transcript.scrollHeight;
  return bubble;
}

async function sendToAssistant(userText) {
  addBubble("user", userText);
  history.push({ role: "user", content: userText });

  setStatus("thinking", "thinking");
  stageHint.textContent = "Verba is thinking…";

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: userText, history: history.slice(0, -1) }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || "Chat request failed");
    const { reply } = await res.json();

    history.push({ role: "assistant", content: reply });
    addBubble("assistant", reply);
    await speak(reply);
  } catch (err) {
    addBubble("error", err.message);
    setStatus("idle", "idle");
    stageHint.textContent = "Click the orb to talk, click again to stop, or type below.";
  }
}

async function speak(text) {
  setStatus("speaking", "speaking");
  stageHint.textContent = "Verba is speaking…";
  try {
    const res = await fetch("/api/text-to-speech", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!res.ok) throw new Error("Speech synthesis failed");
    const blob = await res.blob();
    playback.src = URL.createObjectURL(blob);
    await playback.play();
    playback.onended = () => {
      setStatus("idle", "idle");
      stageHint.textContent = "Click the orb to talk, click again to stop, or type below.";
    };
  } catch (err) {
    addBubble("error", err.message);
    setStatus("idle", "idle");
    stageHint.textContent = "Click the orb to talk, click again to stop, or type below.";
  }
}

async function transcribeAndSend(blob) {
  setStatus("thinking", "transcribing");
  stageHint.textContent = "Transcribing…";
  const formData = new FormData();
  formData.append("audio", blob, "speech.webm");

  try {
    const res = await fetch("/api/speech-to-text", { method: "POST", body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || "Transcription failed");
    const { text } = await res.json();
    if (!text || !text.trim()) {
      throw new Error("Didn't catch that — try again.");
    }
    await sendToAssistant(text.trim());
  } catch (err) {
    addBubble("error", err.message);
    setStatus("idle", "idle");
    stageHint.textContent = "Click the orb to talk, click again to stop, or type below.";
  }
}

let isStarting = false; // guards against a second click landing mid-getUserMedia

async function startRecording() {
  isStarting = true;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    mediaRecorder = new MediaRecorder(stream);
    audioChunks = [];

    mediaRecorder.ondataavailable = (e) => audioChunks.push(e.data);
    mediaRecorder.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(audioChunks, { type: "audio/webm" });
      transcribeAndSend(blob);
    };

    mediaRecorder.start();
    isRecording = true;
    micButton.dataset.recording = "true";
    setStatus("listening", "listening");
    stageHint.textContent = "Listening… click the orb to stop and send.";
  } catch (err) {
    addBubble("error", "Microphone access denied or unavailable.");
  } finally {
    isStarting = false;
  }
}

function stopRecording() {
  if (mediaRecorder && isRecording) {
    mediaRecorder.stop();
    isRecording = false;
    micButton.dataset.recording = "false";
  }
}

// Click to start, click again to stop — no race with mic-permission timing,
// and it works identically with mouse, touch, and keyboard (Enter/Space).
micButton.addEventListener("click", () => {
  if (isStarting) return;
  if (isRecording) {
    stopRecording();
  } else {
    startRecording();
  }
});

composerForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const value = textInput.value.trim();
  if (!value) return;
  textInput.value = "";
  sendToAssistant(value);
});

setStatus("idle", "idle");
