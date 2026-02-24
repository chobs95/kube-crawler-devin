import React, { useState, useEffect, useRef } from 'react';
import './App.css';

const QUICK_PROMPTS = [
  'Summarise node health and capacity',
  'List workloads exceeding CPU requests',
  'Show events impacting the kube-system namespace',
  'What alerts fired in the last hour?',
];

const METRICS = [
  {
    id: 'workloads',
    label: 'Workloads observed',
    value: '128',
    delta: '+6 new',
    tone: 'positive',
  },
  {
    id: 'alerts',
    label: 'Active alerts',
    value: '2',
    delta: 'Stable',
    tone: 'neutral',
  },
  {
    id: 'latency',
    label: 'API latency p95',
    value: '214 ms',
    delta: '-18 ms',
    tone: 'positive',
  },
];
 
function App() {
  const [message, setMessage] = useState('');
  const [messages, setMessages] = useState([
    {
      id: 1,
      type: 'bot',
      content:
        'Welcome to Kube Crawler! How can I help you with your Kubernetes cluster today?',
    },
  ]);
  const [isTyping, setIsTyping] = useState(false);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isTyping]);

  const handleSend = async (overrideMessage) => {
    const outbound = (overrideMessage ?? message).trim();

    if (!outbound) return;

    const userMessage = {
      id: Date.now(),
      type: 'user',
      content: outbound,
    };

    setMessages((prev) => [...prev, userMessage]);
    setIsTyping(true);
    setMessage('');

    try {
      const response = await fetch('/api/process', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ message: outbound }),
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const data = await response.json();

      const botMessage = {
        id: Date.now(),
        type: 'bot',
        content: data.response,
      };
      setMessages((prev) => [...prev, botMessage]);
    } catch (error) {
      const errorMessage = {
        id: Date.now(),
        type: 'bot',
        content: `Error: ${error.message}`,
      };
      setMessages((prev) => [...prev, errorMessage]);
    } finally {
      setIsTyping(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handlePromptClick = (text) => {
    if (isTyping) return;
    handleSend(text);
  };

  const renderAvatar = (type) => (
    <div className={`avatar ${type}-avatar`}>
      {type === 'bot' ? 'AI' : 'You'}
    </div>
  );

  return (
    <div className="app-shell">
      <div className="gradient-blur gradient-blur--one" />
      <div className="gradient-blur gradient-blur--two" />

      <section className="chat-card">
        <header className="header">
          <div className="brand">
            <div className="logo">KC</div>
            <div>
              <p className="eyebrow">AI Copilot</p>
              <h1 className="title">Kube Crawler</h1>
              <p className="subtitle">
                Observe, troubleshoot, and optimize your Kubernetes clusters in real time.
              </p>
            </div>
          </div>

          <div className="status-pill">
            <span className="status-dot" /> Cluster link live
          </div>
        </header>

        <section className="hero-meta">
          <div className="prompt-panel surface-card">
            <div className="prompt-header">
              <div>
                <p className="eyebrow">Quick prompts</p>
                <p className="prompt-copy">Tap to auto-run frequent investigations.</p>
              </div>
              <svg width="32" height="32" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path
                  d="M16 28C22.6274 28 28 22.6274 28 16C28 9.37258 22.6274 4 16 4C9.37258 4 4 9.37258 4 16C4 22.6274 9.37258 28 16 28Z"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  opacity="0.35"
                />
                <path
                  d="M12.5 16L15 18.5L20 13.5"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div className="prompt-pills">
              {QUICK_PROMPTS.map((text) => (
                <button key={text} className="prompt-pill" onClick={() => handlePromptClick(text)} disabled={isTyping}>
                  {text}
                </button>
              ))}
            </div>
          </div>

          <div className="metrics-grid">
            {METRICS.map((metric) => (
              <div key={metric.id} className={`metric-card surface-card metric-card--${metric.tone}`}>
                <p className="metric-label">{metric.label}</p>
                <p className="metric-value">{metric.value}</p>
                <span className="metric-delta">{metric.delta}</span>
              </div>
            ))}
          </div>
        </section>

        <main className="chat-area">
          <div className="messages-scroll">
            {messages.map((msg) => (
              <div key={msg.id} className={`message ${msg.type}`}>
                {renderAvatar(msg.type)}
                <div className="message-content">
                  <div className={`message-bubble ${msg.type}-bubble`}>{msg.content}</div>
                </div>
              </div>
            ))}

            {isTyping && (
              <div className="message bot">
                {renderAvatar('bot')}
                <div className="message-content">
                  <div className="message-bubble bot-bubble typing-indicator">
                    <span className="typing-dots">
                      <span />
                      <span />
                      <span />
                    </span>
                  </div>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>
        </main>

        <footer className="composer">
          <textarea
            rows={1}
            className="message-input"
            placeholder="Ask about workloads, nodes, health..."
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <button
            onClick={() => handleSend()}
            disabled={!message.trim() || isTyping}
            className="send-button"
          >
            <span>Send</span>
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
            >
              <path
                d="M3.4 20.6L20.5 12L3.4 3.4L3.4 10.2L15.3 12L3.4 13.8L3.4 20.6Z"
                fill="currentColor"
              />
            </svg>
          </button>
        </footer>
      </section>
    </div>
  );
}

export default App;
