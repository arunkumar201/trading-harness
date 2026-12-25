import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { MicButton } from "./mic-button";

class Recognition extends EventTarget {
  static last: Recognition;
  constructor() {
    super();
    Recognition.last = this;
  }
  start() {}
  stop() {}
  abort() {}
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("is not there where the browser can't turn speech into text", () => {
  render(<MicButton onWords={() => {}} />);
  expect(screen.queryByRole("button")).toBeNull();
});

it("warns before first use, then writes the words and sends nothing", async () => {
  vi.stubGlobal("SpeechRecognition", Recognition);
  const onWords = vi.fn();
  const user = userEvent.setup();
  render(<MicButton onWords={onWords} />);
  await user.click(screen.getByRole("button", { name: "Voice typing" }));
  expect(screen.getByRole("alertdialog")).toHaveTextContent("vendor's servers");
  await user.click(screen.getByRole("button", { name: "Start listening" }));
  const said = Object.assign(new Event("result"), {
    results: [Object.assign([{ transcript: " how is TCS" }], { isFinal: true })],
  });
  act(() => void Recognition.last.dispatchEvent(said));
  expect(onWords).toHaveBeenCalledWith("how is TCS");
});
