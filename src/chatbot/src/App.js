import React, { useState, useEffect, useRef } from 'react';
import './App.css';

const BUILD_SIGNATURE = 'whatsapp-ui-v3';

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
    console.info('[KubeCrawler] Frontend build signature:', BUILD_SIGNATURE);
    const root = document.getElementById('root');
    if (root) {
      root.dataset.build = BUILD_SIGNATURE;
    }
  }, []);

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

  const renderAvatar = (type) => (
    <div className={`avatar ${type}-avatar`}>
      {type === 'bot' ? 'AI' : 'You'}
    </div>
  );

  return (
    <div className="app-shell whatsapp">
      <section className="chat-card whatsapp">
        <header className="header whatsapp">
          <div className="status-cluster">
            <span className="status-dot" />
            <span className="status-label">kube-crawler · Connected</span>
          </div>
          <div className="thread-meta">
            <p className="eyebrow">Cluster Copilot</p>
            <h1 className="title">Kube Crawler</h1>
            <p className="subtitle">“Drop a prompt and I’ll run the kubectl for you.”</p>
          </div>
        </header>

        <main className="chat-area whatsapp">
          <div className="messages-scroll whatsapp">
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

        <footer className="composer whatsapp">
          <button className="composer-icon" type="button" aria-label="Add attachment" disabled>
            <svg viewBox="0 0 24 24" width="20" height="20">
              <path
                d="M12 18c-3.31 0-6-2.69-6-6V7a4 4 0 1 1 8 0v7a2 2 0 0 1-4 0V9"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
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
