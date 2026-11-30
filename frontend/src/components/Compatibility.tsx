import { useQuery } from '@tanstack/react-query';
import { getCompatibility } from '../api/profile';
import { useAuthStore } from '../store';

export function Compatibility({ name }: { name: string }) {
  const viewer = useAuthStore(state => state.user?.username);
  const match = useQuery({
    queryKey: ['compatibility', viewer, name],
    queryFn: () => getCompatibility(name),
    enabled: Boolean(viewer && viewer !== name),
    staleTime: 30_000,
  });
  if (!viewer || viewer === name) return null;
  const result = match.data?.data;
  return (
    <section className="rounded-lg border border-gray-700 bg-[#27222b] p-4 text-sm text-gray-200">
      <h2 className="mb-2 text-lg font-semibold">Совместимость с {name}</h2>
      {result ? (
        <>
          <p>Общих оценённых тайтлов: {result.common_titles}</p>
          {result.compatibility !== null ? (
            <p className="mt-1 font-semibold">Совпадение вкусов: {Math.round((result.compatibility + 1) * 50)}%</p>
          ) : (
            <p className="mt-1">Пока недостаточно данных для расчёта совместимости.</p>
          )}
        </>
      ) : match.isError ? (
        <p role="alert">Не удалось загрузить совместимость. <button type="button" className="underline" onClick={() => match.refetch()}>Повторить</button></p>
      ) : <p role="status">Загрузка совместимости…</p>}
    </section>
  );
}
