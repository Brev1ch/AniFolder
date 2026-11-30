import { useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { authorName } from '../types/community';
import { useAuthStore } from '../store';
import { Compatibility } from './Compatibility';

export function DiscussionAuthor({ authorId, name }: { authorId: number | null; name: string | null }) {
  const viewer = useAuthStore(state => state.user?.username);
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();
  if (authorId == null || !name || name === 'deleted_user') return <span>{authorName(null)}</span>;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link className="font-semibold text-purple-300 underline" to={'/users/' + encodeURIComponent(name)}>{name}</Link>
        {viewer && viewer !== name && (
          <button type="button" className="text-sm underline" aria-expanded={expanded} aria-controls={panelId} onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Скрыть совместимость' : 'Совместимость'}
          </button>
        )}
      </div>
      <div id={panelId}>{expanded && viewer && viewer !== name && <Compatibility name={name} />}</div>
    </div>
  );
}
