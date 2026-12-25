import { useQueryState } from "nuqs";

import type { TrainedModel } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatDate } from "@/lib/format";

import { CheckCount, StageBadge } from "./model-bits";
import { ModelDrawer } from "./model-drawer";
import { useModels } from "./queries";
import { TrainForm } from "./train-form";
import { Trainings } from "./trainings";
import { MODEL_PARAM, STAGE_FILTERS, STAGE_PARAM } from "./url-params";
import { FEATURES, rangeOf, score, sessions, share, STAGES } from "./words";

/** Every trained model with how it was tested. A forecast never shows here. */
export function ModelsSection() {
  const { data, error, refetch } = useModels();
  const [stage, setStage] = useQueryState("models_stage", STAGE_PARAM);
  const [open, setOpen] = useQueryState("model", MODEL_PARAM);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading models" />;
  }
  const shown = data.models.filter((model) => stage === "all" || model.stage === stage);
  const failed = data.stage_changes.find(({ state }) => state === "failed" || state === "done");
  return (
    <div className="@container h-full overflow-y-auto">
      {error && (
        <p role="alert" className="border-b px-3 py-1.5 text-muted-foreground">
          The newest state couldn't be read. This is what was there before.
        </p>
      )}
      <TrainForm specs={data.specs} prices={data.prices} />
      <Trainings trainings={data.trainings} onOpen={(id) => void setOpen(id)} />
      {failed?.error && (
        <p role="status" className="border-b px-3 py-1.5">
          The last change of {failed.model} was not made: {failed.error}
        </p>
      )}
      <section aria-label="Models">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-1">
          <h3 className="font-medium">Models</h3>
          <ToggleGroup
            type="single"
            size="sm"
            aria-label="Show models"
            value={stage}
            onValueChange={(value) => {
              const next = STAGE_FILTERS.find((id) => id === value);
              if (next) void setStage(next);
            }}
          >
            {STAGE_FILTERS.map((id) => (
              <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs">
                {id === "all" ? "All" : STAGES[id]}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
        {shown.length ? (
          <ModelTable models={shown} onOpen={(id) => void setOpen(id)} />
        ) : (
          <EmptyState title={data.models.length ? "No model is at this stage" : "No model yet"}>
            {!data.models.length &&
              "Start a training above. A new model is a candidate, and nobody sees its forecasts."}
          </EmptyState>
        )}
      </section>
      {open && <ModelDrawer key={open} id={open} onClose={() => void setOpen(null)} />}
    </div>
  );
}

interface TableProps {
  models: readonly TrainedModel[];
  onOpen: (id: string) => void;
}

const ModelTable = ({ models, onOpen }: TableProps) => (
  <table className="data-table">
    <caption className="sr-only">
      Models, newest first. Ranges hold the result with 90% confidence.
    </caption>
    <thead>
      <tr>
        <th scope="col">Forecast</th>
        <th scope="col">Stage</th>
        <th scope="col">Checks</th>
        <th scope="col" className="num hidden @xl:table-cell">
          Return per trade, after costs
        </th>
        <th scope="col" className="num hidden @3xl:table-cell">
          Rank correlation
        </th>
        <th scope="col" className="hidden @2xl:table-cell">
          Trained to
        </th>
      </tr>
    </thead>
    <tbody>
      {models.map((model) => (
        <tr key={model.id}>
          <th scope="row" className="static! font-normal whitespace-normal!">
            <button
              type="button"
              className="rounded-sm text-left font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => onOpen(model.id)}
            >
              {sessions(model.horizon)} ahead
            </button>{" "}
            {model.is_sample && <SampleBadge label="Made-up prices" />}
            <span className="block text-xs text-muted-foreground">
              {FEATURES[model.features]}, {model.id.slice(-8)}
            </span>
          </th>
          <td>
            <StageBadge model={model} />
          </td>
          <td>
            <CheckCount model={model} />
          </td>
          <td className="num hidden @xl:table-cell">
            {rangeOf(model.net_per_period, (value) => share(value))}
          </td>
          <td className="num hidden @3xl:table-cell">
            {rangeOf(model.rank_correlation, (value) => score(value))}
          </td>
          <td className="hidden @2xl:table-cell">{formatDate(model.train_end)}</td>
        </tr>
      ))}
    </tbody>
  </table>
);
