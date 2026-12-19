import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  ChevronDown,
  ChevronUp,
  Database,
  Send,
  Sparkles,
  Trash2,
} from 'lucide-react';
import api from '../api/client';

const QUICK_QUESTIONS = [
  'Who visited my home today?',
  'How many unknown visitors were detected?',
  'When was the last visitor detected?',
  'Which enrolled people were recognized?',
  'Is the camera connected?',
  'Summarize recent security events.',
];

export default function AssistantPage() {
  const [status, setStatus] = useState(null);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [expandedFacts, setExpandedFacts] = useState({});
  const endRef = useRef(null);

  const loadAll = useCallback(async () => {
    try {
      const [statusRes, histRes] = await Promise.all([
        api.get('/api/assistant/status'),
        api.get('/api/assistant/history'),
      ]);
      setStatus(statusRes.data);
      setMessages(histRes.data || []);
      setError('');
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to load AI Security Assistant.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const sendQuestion = async (text) => {
    const q = (text ?? question).trim();
    if (!q || sending) return;
    setError('');
    setQuestion('');
    setSending(true);
    const tempId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: tempId, role: 'user', content: q, created_at: new Date().toISOString() },
    ]);
    try {
      const res = await api.post('/api/assistant/ask', { question: q });
      setMessages((prev) => [
        ...prev,
        {
          id: res.data.message_id,
          role: 'assistant',
          content: res.data.answer,
          provider: res.data.provider,
          model_name: res.data.model_name,
          facts: res.data.facts,
          created_at: new Date().toISOString(),
        },
      ]);
      setStatus((prev) => ({
        ...prev,
        llm_available: res.data.llm_available,
        active_provider: res.data.llm_available ? res.data.provider : 'none',
        message: res.data.status_message,
      }));
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to query the AI Security Assistant.');
      setMessages((prev) => prev.filter((m) => m.id !== tempId));
    } finally {
      setSending(false);
    }
  };

  const handleClearHistory = async () => {
    if (!window.confirm('Clear your AI Security Assistant conversation history?')) return;
    try {
      await api.delete('/api/assistant/history');
      setMessages([]);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to clear history.');
    }
  };

  const toggleFacts = (id) => {
    setExpandedFacts((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <div className="space-y-5 flex flex-col min-h-[calc(100vh-8rem)]">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-white flex items-center gap-2">
            <Bot className="h-6 w-6 text-emerald-400" />
            <span>AI Security Assistant</span>
          </h2>
          <p className="text-sm text-slate-400">
            Grounded strictly in real database records — stored facts are always separated from AI interpretation
          </p>
        </div>
        {messages.length > 0 && (
          <button
            onClick={handleClearHistory}
            className="px-3.5 py-2 rounded-lg bg-navy-800 hover:bg-navy-700 border border-navy-600 text-xs text-slate-300 flex items-center gap-1.5 self-start"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Clear Chat</span>
          </button>
        )}
      </div>

      {/* Honest LLM Provider Status Banner */}
      {status && (
        <div
          className={`p-3.5 rounded-xl border text-xs flex items-start gap-2.5 ${
            status.llm_available
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-200'
              : 'bg-amber-500/10 border-amber-500/30 text-amber-200'
          }`}
        >
          {status.llm_available ? (
            <Sparkles className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
          ) : (
            <Database className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
          )}
          <div>
            <strong>
              {status.llm_available
                ? `Live LLM Connected (${status.active_provider}${status.model_name ? ` · ${status.model_name}` : ''})`
                : 'Database Facts Mode (External / Local LLM Not Available)'}
            </strong>
            <p className="mt-0.5 opacity-90">{status.message}</p>
          </div>
        </div>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Quick Prompts */}
      <div className="flex flex-wrap gap-2">
        {QUICK_QUESTIONS.map((q) => (
          <button
            key={q}
            disabled={sending}
            onClick={() => sendQuestion(q)}
            className="px-3 py-1.5 rounded-full bg-navy-900 hover:bg-navy-800 border border-navy-700 text-xs text-slate-300 hover:text-white transition disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>

      {/* Chat Container */}
      <div className="flex-1 bg-navy-900 border border-navy-700/80 rounded-2xl p-4 sm:p-5 flex flex-col gap-4 overflow-hidden">
        <div className="flex-1 overflow-y-auto space-y-4 max-h-[55vh] pr-1">
          {loading ? (
            <div className="flex justify-center py-12">
              <div className="h-8 w-8 rounded-full border-2 border-blue-500 border-t-transparent animate-spin" />
            </div>
          ) : messages.length === 0 ? (
            <div className="text-center py-12 text-slate-400">
              <Bot className="h-12 w-12 text-slate-600 mx-auto mb-3" />
              <p className="text-sm font-medium text-slate-300">Ask about your real home security data</p>
              <p className="text-xs text-slate-500 mt-1">
                Try one of the quick questions above or type your own below.
              </p>
            </div>
          ) : (
            messages.map((m) => (
              <div
                key={m.id}
                className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-3xl rounded-2xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap ${
                    m.role === 'user'
                      ? 'bg-blue-600 text-white'
                      : 'bg-navy-800 border border-navy-700 text-slate-200'
                  }`}
                >
                  {m.role === 'assistant' && (
                    <div className="flex items-center gap-2 mb-2 text-[11px] text-slate-400">
                      <span className="px-2 py-0.5 rounded-full bg-navy-900 border border-navy-600 text-emerald-300 font-medium">
                        {m.provider === 'db-facts-only'
                          ? 'Verified DB Facts Only'
                          : `LLM: ${m.provider || 'assistant'}${m.model_name ? ` (${m.model_name})` : ''}`}
                      </span>
                    </div>
                  )}
                  <div>{m.content}</div>
                  {m.role === 'assistant' && m.facts && (
                    <div className="mt-3 pt-2 border-t border-navy-700/80">
                      <button
                        onClick={() => toggleFacts(m.id)}
                        className="text-[11px] text-blue-400 hover:text-blue-300 inline-flex items-center gap-1"
                      >
                        <Database className="h-3 w-3" />
                        <span>
                          {expandedFacts[m.id] ? 'Hide' : 'Inspect'} exact stored facts snapshot
                        </span>
                        {expandedFacts[m.id] ? (
                          <ChevronUp className="h-3 w-3" />
                        ) : (
                          <ChevronDown className="h-3 w-3" />
                        )}
                      </button>
                      {expandedFacts[m.id] && (
                        <pre className="mt-2 p-3 rounded-lg bg-navy-950 border border-navy-700 text-[11px] text-slate-300 overflow-x-auto max-h-64">
                          {JSON.stringify(m.facts, null, 2)}
                        </pre>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))
          )}
          {sending && (
            <div className="flex items-start">
              <div className="rounded-2xl px-4 py-3 bg-navy-800 border border-navy-700 text-xs text-slate-400">
                Querying database and preparing response...
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendQuestion();
          }}
          className="flex gap-2 pt-3 border-t border-navy-700/80"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about visitors, alerts, cameras, or recent security events..."
            className="flex-1 px-4 py-2.5 rounded-xl bg-navy-800 border border-navy-600 text-sm text-white focus:outline-none focus:border-blue-500"
          />
          <button
            type="submit"
            disabled={sending || !question.trim()}
            className="px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium flex items-center gap-2 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            <span>Ask</span>
          </button>
        </form>
      </div>
    </div>
  );
}
