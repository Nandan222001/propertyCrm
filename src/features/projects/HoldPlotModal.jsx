import React, { useEffect, useState } from 'react';
import { ModalShell } from '../../components/common/ModalShell';
import { api } from '../../api';

/** Several pages of a resource (the API caps page_size at 200). */
async function listAll(resource) {
  const all = [];
  for (let page = 1; page <= 50; page += 1) {
    const response = await resource.list({ page, page_size: 200 });
    all.push(...(response.data || []));
    if (!response.meta?.has_next) break;
  }
  return all;
}

/** Company hold: keep a free plot back, optionally in a customer's and / or an agent's name. Both are optional. */
export function HoldPlotModal({ plot, close, save }) {
  const [customers, setCustomers] = useState([]);
  const [agents, setAgents] = useState([]);
  const [customerId, setCustomerId] = useState('');
  const [agentId, setAgentId] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    // A role that may not read one of the lists simply gets an empty dropdown.
    listAll(api.customers).then((rows) => alive && setCustomers(rows)).catch(() => {});
    listAll(api.agents).then((rows) => alive && setAgents(rows)).catch(() => {});
    return () => { alive = false; };
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    const problem = await save(plot, true, { customerId: Number(customerId) || undefined, agentId: Number(agentId) || undefined });
    setBusy(false);
    if (problem) setError(problem); else close();
  };

  return (
    <ModalShell title={`Company hold — plot ${plot[0]}`} subtitle={`${plot[8]} · not for sale while held`} onClose={close}>
      <form onSubmit={submit} noValidate>
        <div className="form-grid">
          <label>Select customer (optional)
            <select value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
              <option value="">No customer</option>
              {customers.map((c) => <option key={c.id} value={c.id}>{c.name}{c.mobile ? ` · ${c.mobile}` : ''}</option>)}
            </select>
          </label>
          <label>Select agent (optional)
            <select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              <option value="">No agent</option>
              {agents.map((a) => <option key={a.id} value={a.id}>{a.name}{a.code ? ` (${a.code})` : ''}</option>)}
            </select>
          </label>
        </div>
        <p className="field-hint">Leave both empty to simply keep the plot back for the company. Releasing the hold clears them.</p>
        {error && <p className="form-error">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="button button-white" onClick={close}>Cancel</button>
          <button type="submit" className="button button-primary" disabled={busy}>{busy ? 'Holding…' : 'Hold plot'}</button>
        </div>
      </form>
    </ModalShell>
  );
}
