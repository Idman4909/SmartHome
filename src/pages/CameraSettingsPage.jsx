import React, { useCallback, useEffect, useState } from 'react';
import { Camera, Plus, Radar, Trash2, X } from 'lucide-react';
import api from '../api/client';

export default function CameraSettingsPage() {
  const [cameras, setCameras] = useState([]);
  const [probed, setProbed] = useState([]);
  const [probing, setProbing] = useState(false);
  const [showModal, setShowModal] = useState(false);
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState('');
  const [form, setForm] = useState({
    name: 'Laptop Front Camera',
    source_identifier: '0',
    location: 'Main Entrance',
    resolution_width: 640,
    resolution_height: 480,
    fps: 15,
    is_enabled: true,
  });

  const fetchCameras = useCallback(async () => {
    const res = await api.get('/api/cameras');
    setCameras(res.data || []);
  }, []);

  useEffect(() => {
    fetchCameras();
  }, [fetchCameras]);

  const handleProbe = async () => {
    setProbing(true);
    setError('');
    try {
      const res = await api.get('/api/cameras/probe');
      setProbed(res.data || []);
    } catch (err) {
      setError(err.response?.data?.detail || 'Camera probe failed.');
    } finally {
      setProbing(false);
    }
  };

  const openAdd = (sourceId = '0') => {
    setEditing(null);
    setForm({
      name: sourceId === '0' ? 'Laptop Front Camera' : `Camera #${sourceId}`,
      source_identifier: String(sourceId),
      location: 'Main Entrance',
      resolution_width: 640,
      resolution_height: 480,
      fps: 15,
      is_enabled: true,
    });
    setShowModal(true);
  };

  const openEdit = (cam) => {
    setEditing(cam);
    setForm({
      name: cam.name,
      source_identifier: cam.source_identifier,
      location: cam.location,
      resolution_width: cam.resolution_width,
      resolution_height: cam.resolution_height,
      fps: cam.fps,
      is_enabled: cam.is_enabled,
    });
    setShowModal(true);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setError('');
    try {
      if (editing) {
        await api.put(`/api/cameras/${editing.id}`, form);
      } else {
        await api.post('/api/cameras', form);
      }
      setShowModal(false);
      fetchCameras();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to save camera.');
    }
  };

  const handleDelete = async (id) => {
    await api.delete(`/api/cameras/${id}`);
    fetchCameras();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Camera Settings</h2>
          <p className="text-sm text-slate-400">
            Configure laptop webcams (index 0, 1...) or RTSP/IP camera streams
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleProbe}
            disabled={probing}
            className="px-4 py-2 rounded-lg bg-navy-800 hover:bg-navy-700 border border-navy-600 text-xs font-medium text-slate-200 flex items-center gap-2"
          >
            <Radar className="h-4 w-4 text-emerald-400" />
            <span>{probing ? 'Scanning...' : 'Scan Local Webcams'}</span>
          </button>
          <button
            onClick={() => openAdd('0')}
            className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium flex items-center gap-2"
          >
            <Plus className="h-4 w-4" />
            <span>Add Camera</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
          {error}
        </div>
      )}

      {probed.length > 0 && (
        <div className="bg-navy-900 border border-emerald-500/30 rounded-2xl p-4 space-y-2">
          <p className="text-xs font-semibold text-emerald-400">Detected Local Cameras</p>
          <div className="flex flex-wrap gap-3">
            {probed.map((p) => (
              <div
                key={p.index}
                className="px-3 py-2 rounded-xl bg-navy-800 border border-navy-700 flex items-center gap-3 text-xs"
              >
                <span className="text-white font-medium">
                  {p.name} ({p.width}x{p.height})
                </span>
                <button
                  onClick={() => openAdd(String(p.index))}
                  className="px-2.5 py-1 rounded bg-emerald-600 text-white"
                >
                  Use
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {cameras.length === 0 ? (
          <div className="md:col-span-2 bg-navy-900 border border-navy-700/80 rounded-2xl p-12 text-center">
            <Camera className="h-12 w-12 text-slate-600 mx-auto mb-3" />
            <p className="text-sm text-slate-300">No cameras configured yet.</p>
          </div>
        ) : (
          cameras.map((cam) => (
            <div
              key={cam.id}
              className="bg-navy-900 border border-navy-700/80 rounded-2xl p-5 flex flex-col justify-between gap-4"
            >
              <div>
                <div className="flex items-start justify-between">
                  <div>
                    <h3 className="text-base font-semibold text-white">{cam.name}</h3>
                    <p className="text-xs text-slate-400">{cam.location}</p>
                  </div>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium ${
                      cam.status === 'connected'
                        ? 'bg-emerald-500/15 text-emerald-400'
                        : cam.status === 'error'
                        ? 'bg-rose-500/15 text-rose-300'
                        : 'bg-slate-600/20 text-slate-400'
                    }`}
                  >
                    {cam.status}
                  </span>
                </div>
                <div className="mt-3 text-xs text-slate-400 space-y-1">
                  <p>Source Index / URL: {cam.source_identifier}</p>
                  <p>
                    Resolution: {cam.resolution_width}x{cam.resolution_height} @ {cam.fps} FPS
                  </p>
                  <p>Enabled: {cam.is_enabled ? 'Yes' : 'No'}</p>
                  {cam.last_error && <p className="text-rose-300">Error: {cam.last_error}</p>}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-navy-700/80">
                <button
                  onClick={() => openEdit(cam)}
                  className="px-3 py-1.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-xs text-slate-200"
                >
                  Edit
                </button>
                <button
                  onClick={() => handleDelete(cam.id)}
                  className="px-3 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-xs text-rose-400 flex items-center gap-1"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>Delete</span>
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      {showModal && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="max-w-md w-full bg-navy-900 border border-navy-700 rounded-2xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-base font-semibold text-white">
                {editing ? 'Edit Camera' : 'Add Camera'}
              </h3>
              <button onClick={() => setShowModal(false)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSave} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Camera Name</label>
                <input
                  type="text"
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">
                  Source Index (0 for laptop webcam) or RTSP URL
                </label>
                <input
                  type="text"
                  required
                  value={form.source_identifier}
                  onChange={(e) => setForm({ ...form, source_identifier: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Location</label>
                <input
                  type="text"
                  required
                  value={form.location}
                  onChange={(e) => setForm({ ...form, location: e.target.value })}
                  className="w-full px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Width</label>
                  <input
                    type="number"
                    value={form.resolution_width}
                    onChange={(e) => setForm({ ...form, resolution_width: Number(e.target.value) })}
                    className="w-full px-2.5 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Height</label>
                  <input
                    type="number"
                    value={form.resolution_height}
                    onChange={(e) => setForm({ ...form, resolution_height: Number(e.target.value) })}
                    className="w-full px-2.5 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">FPS</label>
                  <input
                    type="number"
                    value={form.fps}
                    onChange={(e) => setForm({ ...form, fps: Number(e.target.value) })}
                    className="w-full px-2.5 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-300 pt-1">
                <input
                  type="checkbox"
                  checked={form.is_enabled}
                  onChange={(e) => setForm({ ...form, is_enabled: e.target.checked })}
                  className="rounded bg-navy-800 border-navy-600"
                />
                <span>Camera enabled</span>
              </label>
              <div className="flex justify-end gap-2 pt-3">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-4 py-2 rounded-lg bg-navy-800 text-slate-300 text-sm"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium"
                >
                  Save Camera
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
