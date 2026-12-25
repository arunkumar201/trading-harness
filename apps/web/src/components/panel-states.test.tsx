import { screen } from "@testing-library/react";
import { LandmarkIcon } from "lucide-react";
import { expect, it, vi } from "vitest";

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Progress } from "@/components/ui/progress";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { Textarea } from "@/components/ui/textarea";
import { ApiError } from "@/api/client";
import { renderPanel } from "@/test/render";

import { EmptyState, ErrorState, InlineBanner, LoadingState } from "./panel-states";

it.each(["list", "table", "cards", "chart"] as const)(
  "renders LoadingState %s variant with status role",
  (variant) => {
    renderPanel(<LoadingState label={`Loading ${variant}`} variant={variant} rows={4} />);
    expect(screen.getByRole("status")).toHaveTextContent(`Loading ${variant}`);
  },
);

it("renders EmptyState with optional icon and action", () => {
  renderPanel(
    <EmptyState
      icon={<LandmarkIcon />}
      title="No brokers connected"
      action={<Button size="sm">Connect broker</Button>}
    >
      Connect a read-only broker to view holdings.
    </EmptyState>,
  );
  expect(screen.getByText("No brokers connected")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Connect broker" })).toBeInTheDocument();
});

it("renders ErrorState with title, message, and retry callback", async () => {
  const retry = vi.fn();
  const { user } = renderPanel(
    <ErrorState
      title="Could not load orders"
      error={new ApiError("timeout", "Request timed out")}
      onRetry={retry}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Could not load orders");
  expect(screen.getByRole("alert")).toHaveTextContent("Request timed out");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalledTimes(1);
});

it("renders InlineBanner variants and dismiss action", async () => {
  const dismiss = vi.fn();
  const { user } = renderPanel(
    <>
      <InlineBanner variant="warning" title="Stale feed" onDismiss={dismiss}>
        Prices are delayed by 15 minutes.
      </InlineBanner>
      <InlineBanner variant="destructive" title="Execution halted">
        Daily loss limit reached.
      </InlineBanner>
      <InlineBanner variant="sample">Simulated order book.</InlineBanner>
    </>,
  );
  expect(screen.getAllByRole("status")[0]).toHaveTextContent("Stale feed");
  expect(screen.getByRole("alert")).toHaveTextContent("Execution halted");
  expect(screen.getAllByRole("status")[1]).toHaveTextContent("Simulated order book.");
  await user.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(dismiss).toHaveBeenCalledTimes(1);
});

it("renders semantic Badge variants", () => {
  renderPanel(
    <div className="flex gap-1">
      <Badge variant="up">+2.4%</Badge>
      <Badge variant="down">-1.1%</Badge>
      <Badge variant="warning">Stale</Badge>
      <Badge variant="info">NSE</Badge>
      <Badge variant="sample">Paper</Badge>
    </div>,
  );
  for (const text of ["+2.4%", "-1.1%", "Stale", "NSE", "Paper"]) {
    expect(screen.getByText(text)).toBeInTheDocument();
  }
});

it("opens Sheet drawer and toggles Sidebar, Checkbox, Collapsible, and Accordion", async () => {
  const { user } = renderPanel(
    <SidebarProvider defaultOpen>
      <Sidebar>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupLabel>Desk</SidebarGroupLabel>
            <SidebarMenu>
              <SidebarMenuItem>
                <SidebarMenuButton isActive tooltip="Workspace">
                  <span>Workspace</span>
                </SidebarMenuButton>
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarGroup>
        </SidebarContent>
      </Sidebar>
      <SidebarInset>
        <SidebarTrigger />
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink href="/">Home</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>Overview</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <Card>
          <CardHeader>
            <CardTitle>Controls</CardTitle>
            <CardDescription>Verify new primitives</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Avatar size="sm">
              <AvatarFallback>AR</AvatarFallback>
            </Avatar>
            <Progress value={60} aria-label="Setup progress" />
            <Textarea aria-label="Notes" defaultValue="Paper trading note" />
            <Checkbox aria-label="Accept terms" />
            <Alert variant="info">
              <AlertTitle>Info</AlertTitle>
              <AlertDescription>Paper-only mode active.</AlertDescription>
            </Alert>
            <Collapsible>
              <CollapsibleTrigger asChild>
                <Button size="sm">More</Button>
              </CollapsibleTrigger>
              <CollapsibleContent>Extra details</CollapsibleContent>
            </Collapsible>
            <Accordion type="single" collapsible>
              <AccordionItem value="a">
                <AccordionTrigger>Section A</AccordionTrigger>
                <AccordionContent>Section A body</AccordionContent>
              </AccordionItem>
            </Accordion>
            <Sheet>
              <SheetTrigger asChild>
                <Button size="sm">Open drawer</Button>
              </SheetTrigger>
              <SheetContent>
                <SheetHeader>
                  <SheetTitle>Inspector</SheetTitle>
                  <SheetDescription>Order audit</SheetDescription>
                </SheetHeader>
              </SheetContent>
            </Sheet>
          </CardContent>
        </Card>
      </SidebarInset>
    </SidebarProvider>,
  );

  expect(screen.getByText("AR")).toBeInTheDocument();
  expect(screen.getByRole("progressbar", { name: "Setup progress" })).toBeInTheDocument();
  expect(screen.getByLabelText("Notes")).toHaveValue("Paper trading note");

  const checkbox = screen.getByRole("checkbox", { name: "Accept terms" });
  expect(checkbox).not.toBeChecked();
  await user.click(checkbox);
  expect(checkbox).toBeChecked();

  await user.click(screen.getByRole("button", { name: "More" }));
  expect(screen.getByText("Extra details")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Section A" }));
  expect(screen.getByText("Section A body")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Open drawer" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("Inspector");
});
