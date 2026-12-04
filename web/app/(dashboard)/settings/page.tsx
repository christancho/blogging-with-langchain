'use client';

import { Fragment, useState, useEffect, useRef, FormEvent } from 'react';
import Link from 'next/link';
import { settings, OpenRouterModel, NodeLLMSettings, ReasoningEffort } from '@/lib/api';
import { capsFor, rowCaps, rowControls, modelLabel, autoConfigErrors, AUTO_MODEL } from '@/lib/modelCaps';
import ModelCombobox from '@/components/ModelCombobox';
import AutoPoolEditor from '@/components/AutoPoolEditor';

const TONE_PRESETS = [
  { name: 'Conversational', value: 'friendly, conversational, and approachable — like a knowledgeable friend explaining something they care about, while remaining authoritative and well-researched' },
  { name: 'Expert Casual', value: 'knowledgeable yet informal — like a senior colleague sharing hard-won insights over coffee, mixing technical depth with relatable language' },
  { name: 'Storyteller', value: 'narrative-driven and engaging — weaving real-world stories and examples throughout, making complex topics feel like compelling reads rather than textbooks' },
  { name: 'Practical', value: 'direct, actionable, and results-focused — every paragraph earns its place by teaching the reader something they can use immediately, with minimal fluff' },
  { name: 'Thought Leader', value: 'bold, opinionated, and forward-looking — taking clear positions on industry trends, challenging conventional wisdom, and backing claims with evidence' },
];

const REASONING_EFFORTS: ReasoningEffort[] = ['off', 'low', 'medium', 'high', 'xhigh', 'max'];

const NODE_LABELS: Record<string, string> = {
  query_generator: 'Query generator',
  content_synthesizer: 'Content synthesizer',
  audience_analysis: 'Audience analysis',
  writer: 'Writer',
  fact_checker: 'Fact checker',
  editor: 'Editor',
  seo: 'SEO',
  formatter: 'Formatter',
};

export default function SettingsPage() {
  const [tone, setTone] = useState('');
  const [toneDisplay, setToneDisplay] = useState('');
  const [wordCount, setWordCount] = useState(3500);
  const [nodeSettings, setNodeSettings] = useState<Record<string, NodeLLMSettings>>({});
  const [llmModel, setLlmModel] = useState('');
  const [jevAvailable, setJevAvailable] = useState(false);
  const [autoPublish, setAutoPublish] = useState(true);
  const [models, setModels] = useState<OpenRouterModel[]>([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  // Nodes switched back to the default model since load; saved as model: null.
  const [resetModelNodes, setResetModelNodes] = useState<Set<string>>(new Set());

  const [showToneDropdown, setShowToneDropdown] = useState(false);
  const toneInputRef = useRef<HTMLInputElement>(null);
  const toneDropdownRef = useRef<HTMLDivElement>(null);

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [settingsSaved, setSettingsSaved] = useState(false);
  const [passwordSaved, setPasswordSaved] = useState(false);
  const [settingsError, setSettingsError] = useState('');
  const [passwordError, setPasswordError] = useState('');
  const [savingSettings, setSavingSettings] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);
  const [settingsLoadError, setSettingsLoadError] = useState('');

  useEffect(() => {
    settings.get().then(s => {
      setTone(s.default_tone);
      const matched = TONE_PRESETS.find(p => p.value === s.default_tone);
      setToneDisplay(matched ? matched.name : s.default_tone);
      setWordCount(s.default_word_count);
      setNodeSettings(s.llm_node_settings);
      setLlmModel(s.llm_model);
      setJevAvailable(s.jev_available);
      setAutoPublish(s.auto_publish_to_ghost);
    }).catch((err) => {
      console.error('Failed to load settings:', err);
      setSettingsLoadError('Failed to load settings. Please refresh the page.');
    });

    settings.getModels().then(ms => {
      setModels(ms);
    }).catch((err) => console.error('Failed to load models:', err))
      .finally(() => setModelsLoading(false));
  }, []);

  // Close the tone dropdown when clicking outside
  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (
        toneDropdownRef.current && !toneDropdownRef.current.contains(e.target as Node) &&
        toneInputRef.current && !toneInputRef.current.contains(e.target as Node)
      ) {
        setShowToneDropdown(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // Capabilities of the default model; null when unknown (model list not
  // loaded, or the saved id isn't in it).
  const caps = capsFor(models, llmModel);

  function updateNode(node: string, patch: Partial<NodeLLMSettings>) {
    if ('model' in patch) {
      setResetModelNodes(prev => {
        const next = new Set(prev);
        if (patch.model === undefined) next.add(node);
        else next.delete(node);
        return next;
      });
    }
    setNodeSettings(prev => ({ ...prev, [node]: { ...prev[node], ...patch } }));
  }

  /**
   * Handle a step's model pick. Auto seeds a one-model pool (the row's
   * effective model) unless the row already has an auto block; any other
   * pick drops the local auto block.
   */
  function changeNodeModel(node: string, s: NodeLLMSettings, m: string | null) {
    if (m === AUTO_MODEL) {
      const current = s.model && s.model !== AUTO_MODEL ? s.model : llmModel;
      updateNode(node, {
        model: AUTO_MODEL,
        auto: s.auto ?? { pool: [current], fallback: current, min_confidence: 0.6 },
      });
    } else {
      updateNode(node, { model: m ?? undefined, auto: undefined });
    }
  }

  async function handleSaveSettings(e: FormEvent) {
    e.preventDefault();
    setSettingsError('');
    setSettingsSaved(false);
    if (!llmModel) {
      setSettingsError('Please select a model before saving.');
      return;
    }
    for (const [node, s] of Object.entries(nodeSettings)) {
      if (s.model !== AUTO_MODEL || !jevAvailable) continue;
      const errors = autoConfigErrors(s.auto);
      if (errors.length > 0) {
        setSettingsError(`${NODE_LABELS[node] ?? node}: ${errors[0]}`);
        return;
      }
    }
    setSavingSettings(true);
    try {
      await settings.update({
        default_tone: tone,
        default_word_count: wordCount,
        llm_model: llmModel,
        llm_node_settings: Object.fromEntries(
          Object.entries(nodeSettings).map(([node, s]) => {
            if (resetModelNodes.has(node)) return [node, { ...s, model: null }];
            // The server rejects Auto saves without the key; leave a stored Auto step untouched.
            if (s.model === AUTO_MODEL && !jevAvailable) {
              const { model: _model, auto: _auto, ...rest } = s;
              return [node, rest];
            }
            return [node, s];
          })
        ),
        auto_publish_to_ghost: autoPublish,
      });
      setResetModelNodes(new Set());
      setSettingsSaved(true);
      setTimeout(() => setSettingsSaved(false), 2000);
    } catch (err) {
      console.error('Failed to save settings:', err);
      setSettingsError('Failed to save settings.');
    } finally {
      setSavingSettings(false);
    }
  }

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    setPasswordError('');
    setPasswordSaved(false);
    if (newPassword !== confirmPassword) {
      setPasswordError('Passwords do not match.');
      return;
    }
    setSavingPassword(true);
    try {
      await settings.changePassword({ new_password: newPassword, confirm_password: confirmPassword });
      setPasswordSaved(true);
      setNewPassword('');
      setConfirmPassword('');
      setTimeout(() => setPasswordSaved(false), 2000);
    } catch (err) {
      console.error('Failed to change password:', err);
      setPasswordError('Failed to change password.');
    } finally {
      setSavingPassword(false);
    }
  }

  return (
    <div className="max-w-2xl space-y-8">
      <h1 className="text-xl font-semibold">Settings</h1>

      {settingsLoadError && (
        <div className="bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg px-4 py-3">
          {settingsLoadError}
        </div>
      )}

      {/* Sites */}
      <div className="bg-white shadow rounded-lg p-5 flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-gray-700">Ghost Sites</h2>
          <p className="text-xs text-gray-400 mt-1">Blogs you can publish to, with their Ghost URL and Admin key.</p>
        </div>
        <Link href="/settings/sites" className="text-sm text-blue-600 hover:underline">Manage sites →</Link>
      </div>

      {/* Defaults */}
      <div className="bg-white shadow rounded-lg p-5">
        <h2 className="text-sm font-semibold text-gray-700 mb-4">Generation Defaults</h2>
        <form onSubmit={handleSaveSettings} className="space-y-4">

          {/* Model selector */}
          <div>
            <label htmlFor="llm-model" className="block text-sm font-medium text-gray-700 mb-1">Default model</label>
            <ModelCombobox
              id="llm-model"
              ariaLabel="Default model"
              value={llmModel}
              onChange={m => setLlmModel(m ?? '')}
              models={models}
              loading={modelsLoading}
            />
          </div>

          {/* Per-node reasoning effort / temperature */}
          <div>
            <p className="block text-sm font-medium text-gray-700 mb-1">Model &amp; reasoning per step</p>
            <p className="text-xs text-gray-500 mb-2">
              {caps ? (
                <>
                  Default model supports:{' '}
                  <span className={caps.reasoning ? 'text-green-700' : 'text-gray-400 line-through'}>reasoning effort</span>
                  {' · '}
                  <span className={caps.temperature ? 'text-green-700' : 'text-gray-400 line-through'}>temperature</span>
                </>
              ) : modelsLoading ? (
                'Checking what the default model supports…'
              ) : (
                'Unknown default model capabilities — settings are sent as configured.'
              )}
            </p>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-gray-500 text-left">
                  <th className="font-normal pb-1">Step</th>
                  <th className="font-normal pb-1">Model</th>
                  <th className="font-normal pb-1">Effort</th>
                  <th className="font-normal pb-1">Temperature</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(nodeSettings).map(([node, s]) => {
                  const { effortEnabled, temperatureEnabled } = rowControls(
                    rowCaps(models, s, llmModel), s,
                  );
                  return (
                  <Fragment key={node}>
                  <tr>
                    <td className="py-1 pr-2 text-gray-700">{NODE_LABELS[node] ?? node}</td>
                    <td className="py-1 pr-2">
                      <ModelCombobox
                        id={`model-${node}`}
                        ariaLabel={`${NODE_LABELS[node] ?? node} model`}
                        value={s.model ?? null}
                        onChange={m => changeNodeModel(node, s, m)}
                        models={models}
                        loading={modelsLoading}
                        defaultLabel={`Default (${modelLabel(models, llmModel)})`}
                        allowAuto={jevAvailable}
                      />
                    </td>
                    <td className="py-1 pr-2">
                      <select
                        aria-label={`${NODE_LABELS[node] ?? node} effort`}
                        value={s.effort}
                        disabled={!effortEnabled}
                        onChange={e => updateNode(node, { effort: e.target.value as ReasoningEffort })}
                        className="w-full border border-gray-300 rounded-md px-2 py-1 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-gray-50 disabled:text-gray-400"
                      >
                        {REASONING_EFFORTS.map(effort => (
                          <option key={effort} value={effort}>{effort}</option>
                        ))}
                      </select>
                    </td>
                    <td className="py-1">
                      <input
                        aria-label={`${NODE_LABELS[node] ?? node} temperature`}
                        type="number"
                        min={0}
                        max={2}
                        step={0.05}
                        value={s.temperature}
                        disabled={!temperatureEnabled}
                        onChange={e => updateNode(node, { temperature: Number(e.target.value) })}
                        className="w-full border border-gray-300 rounded-md px-2 py-1 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-gray-50 disabled:text-gray-400"
                      />
                    </td>
                  </tr>
                  {s.model === AUTO_MODEL && !jevAvailable && (
                    <tr>
                      <td colSpan={4} className="pb-2 text-xs text-amber-700">
                        JEV unavailable — running on fallback {modelLabel(models, s.auto?.fallback ?? llmModel)}
                      </td>
                    </tr>
                  )}
                  {s.model === AUTO_MODEL && jevAvailable && s.auto && (
                    <AutoPoolEditor
                      node={node}
                      value={s.auto}
                      onChange={a => updateNode(node, { auto: a })}
                      models={models}
                      loading={modelsLoading}
                    />
                  )}
                  </Fragment>
                  );
                })}
              </tbody>
            </table>
            <p className="text-xs text-gray-400 mt-1">
              Effort controls how much the model thinks (cost and latency); temperature controls randomness.
              A model can&apos;t use both at once: when it supports both, set a step&apos;s effort to
              &ldquo;off&rdquo; to use its temperature.
            </p>
          </div>

          {/* Tone */}
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Default tone</label>
            <div className="relative">
              <input
                ref={toneInputRef}
                type="text"
                value={toneDisplay}
                onChange={e => { setTone(e.target.value); setToneDisplay(e.target.value); setShowToneDropdown(true); }}
                onFocus={() => setShowToneDropdown(true)}
                placeholder="e.g. informative and insightful"
                className="w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              {showToneDropdown && (
                <div
                  ref={toneDropdownRef}
                  className="absolute z-10 w-full mt-1 bg-white border border-gray-200 rounded-md shadow-lg overflow-hidden"
                >
                  {TONE_PRESETS.map(preset => (
                    <button
                      key={preset.name}
                      type="button"
                      onClick={() => { setTone(preset.value); setToneDisplay(preset.name); setShowToneDropdown(false); }}
                      className={`w-full text-left px-3 py-2 text-sm hover:bg-blue-50 ${tone === preset.value ? 'bg-blue-50 font-medium' : ''}`}
                    >
                      <span className="block text-gray-900 font-medium">{preset.name}</span>
                      <span className="block text-xs text-gray-400">{preset.value}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Word count */}
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Default word count</label>
            <input
              type="number"
              value={wordCount}
              onChange={e => setWordCount(Number(e.target.value))}
              min={500}
              max={10000}
              className="w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          {/* Auto-publish toggle */}
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-medium text-gray-700">Auto-publish to Ghost</p>
              <p className="text-xs text-gray-400 mt-0.5">
                When off, the pipeline skips publishing and you trigger it manually from the preview page.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={autoPublish}
              onClick={() => setAutoPublish(v => !v)}
              className={`relative inline-flex h-6 w-11 flex-shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 ${autoPublish ? 'bg-blue-600' : 'bg-gray-200'}`}
            >
              <span
                className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow ring-0 transition duration-200 ${autoPublish ? 'translate-x-5' : 'translate-x-0'}`}
              />
            </button>
          </div>

          {settingsError && <p className="text-red-600 text-sm">{settingsError}</p>}
          <button
            type="submit"
            disabled={savingSettings}
            className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700 disabled:opacity-50"
          >
            {settingsSaved ? '✓ Saved' : savingSettings ? 'Saving…' : 'Save'}
          </button>
        </form>
      </div>

      {/* Change password */}
      <div className="bg-white shadow rounded-lg p-5">
        <h2 className="text-sm font-semibold text-gray-700 mb-4">Change Password</h2>
        <form onSubmit={handleChangePassword} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">New password</label>
            <input
              type="password"
              value={newPassword}
              onChange={e => setNewPassword(e.target.value)}
              required
              className="w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Confirm password</label>
            <input
              type="password"
              value={confirmPassword}
              onChange={e => setConfirmPassword(e.target.value)}
              required
              className="w-full border border-gray-300 rounded-md px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          {passwordError && <p className="text-red-600 text-sm">{passwordError}</p>}
          <button
            type="submit"
            disabled={savingPassword}
            className="px-4 py-2 bg-gray-800 text-white text-sm rounded-md hover:bg-gray-900 disabled:opacity-50"
          >
            {passwordSaved ? '✓ Changed' : savingPassword ? 'Saving…' : 'Change password'}
          </button>
        </form>
      </div>

      {/* Integration status */}
      <div className="bg-white shadow rounded-lg p-5">
        <h2 className="text-sm font-semibold text-gray-700 mb-3">Integration Status</h2>
        <p className="text-xs text-gray-400">
          API: <span className="font-mono">/api/proxy</span>
        </p>
        <p className="text-xs text-gray-400 mt-1">
          Ghost credentials are managed under Sites. Brave Search and OpenRouter credentials are managed via environment variables on the API service.
        </p>
      </div>
    </div>
  );
}
