import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { actionPlan } from "../../test/actionFixtures";

import { ApprovalSheet } from "./ApprovalSheet";

it.each([true, false])(
  "distinguishes reversible=%s at the signature control",
  (reversible) => {
    const { container } = render(
      <ApprovalSheet
        plan={{ ...actionPlan, reversible }}
        onOpenReceipt={vi.fn()}
      />,
    );
    const sign = container.querySelector(
      ".approval-controls button:last-child",
    );
    expect(sign).toHaveClass(
      reversible ? "ui-button-primary" : "ui-button-destructive",
    );
    expect(sign).not.toHaveClass(
      reversible ? "ui-button-destructive" : "ui-button-primary",
    );
  },
);
