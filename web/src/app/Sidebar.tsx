import { useRef, useState } from "react";

import { version } from "../../package.json";
import { Icon } from "../components/Icon";
import { useI18n } from "../i18n/useI18n";

import { ActorBadge } from "./ActorBadge";
import { findNavLocation, navGroups } from "./navigation";
import { useNavigationFocus } from "./useNavigationFocus";
import { useNavigationLayout } from "./useNavigationLayout";
import "./navigation.css";

import type { NavGroupId, NavItem, Page } from "./navigation";
import type { ActorIdentity } from "./useActorIdentity";
import type { Dataset } from "../api/types";
import type { ObjectKind } from "../features/object/navigation";

export function Sidebar({
  identity,
  page,
  datasets,
  error,
  pending = 0,
  objectKind,
  collapsed,
  collapsedGroups,
  onToggleCollapsed,
  onToggleGroup,
}: {
  identity?: ActorIdentity;
  page: Page;
  datasets: Dataset[];
  error: string;
  pending?: number;
  objectKind?: ObjectKind;
  collapsed?: boolean;
  collapsedGroups?: readonly NavGroupId[];
  onToggleCollapsed?: () => void;
  onToggleGroup?: (groupId: NavGroupId) => void;
}) {
  const { t } = useI18n();
  const { allModules, toggleModules } = useNavigationFocus();
  const [internalCollapsed, setInternalCollapsed] = useState(false);
  const [internalGroups, setInternalGroups] = useState<NavGroupId[]>([]);
  const drawer = useRef<HTMLDialogElement>(null);
  const layout = useNavigationLayout();
  const isDrawer = layout === "drawer";
  const isCollapsed =
    layout === "rail" ||
    (layout === "desktop" && (collapsed ?? internalCollapsed));
  const closeDrawer = () => {
    drawer.current?.close();
  };
  const activeCollapsedGroups = collapsedGroups ?? internalGroups;
  const toggleLabel = t(
    isDrawer
      ? "closeNavigation"
      : isCollapsed
        ? "expandSidebar"
        : "collapseSidebar",
  );
  const activeItemId = findNavLocation(page, objectKind)?.itemId ?? page;

  function handleToggleCollapsed() {
    if (isDrawer) {
      closeDrawer();
      return;
    }
    if (onToggleCollapsed) onToggleCollapsed();
    else setInternalCollapsed((previous) => !previous);
  }

  function handleToggleGroup(groupId: NavGroupId) {
    if (onToggleGroup) onToggleGroup(groupId);
    else {
      setInternalGroups((previous) =>
        previous.includes(groupId)
          ? previous.filter((id) => id !== groupId)
          : [...previous, groupId],
      );
    }
  }

  const menu = (
    <aside
      className="sidebar"
      data-collapsed={isCollapsed ? "true" : undefined}
    >
      <div className="sidebar-header">
        <a
          className="brand"
          href="#/workbench"
          onClick={closeDrawer}
          aria-label={t("datakeelHome")}
        >
          <span className="brand-mark">
            <span />
            <span />
            <span />
          </span>
          <span className="brand-text">{t("datakeel")}</span>
          <span className="brand-dot">.</span>
        </a>
        <button
          type="button"
          className="sidebar-toggle"
          aria-label={toggleLabel}
          aria-expanded={!isCollapsed}
          title={toggleLabel}
          onClick={() => {
            handleToggleCollapsed();
          }}
        >
          <Icon name={isDrawer ? "close" : "sidebar"} size={16} />
        </button>
      </div>
      <button
        type="button"
        className="nav-view-toggle"
        aria-label={t(allModules ? "allModules" : "focusedView")}
        aria-expanded={allModules}
        aria-controls="primary-navigation"
        title={t(allModules ? "navShowFocused" : "navShowAll")}
        onClick={toggleModules}
      >
        <Icon name={allModules ? "grid" : "layers"} size={15} />
        <span>{t(allModules ? "allModules" : "focusedView")}</span>
        {!allModules && (
          <span className="nav-more" aria-hidden="true">
            {t("navMore", {
              count: navGroups
                .flatMap((group): readonly NavItem[] => group.items)
                .filter((item) => item.advanced && item.id !== activeItemId)
                .length,
            })}
          </span>
        )}
        <Icon name="chevron" size={12} />
      </button>
      <nav
        id="primary-navigation"
        className="nav"
        aria-label={t("mainNavigation")}
      >
        {navGroups.map((group) => {
          const items: readonly NavItem[] = group.items;
          const activeAdvanced = items.some(
            (item) => item.id === activeItemId && item.advanced,
          );
          const groupCollapsed =
            activeCollapsedGroups.includes(group.id) && !activeAdvanced;
          return (
            <div
              className="nav-group"
              key={group.id}
              data-nav-group={group.id}
              data-group-collapsed={groupCollapsed ? "true" : undefined}
            >
              <button
                type="button"
                className="nav-group-toggle"
                aria-expanded={!groupCollapsed}
                aria-controls={`nav-${group.id}`}
                onClick={() => {
                  handleToggleGroup(group.id);
                }}
              >
                <span className="nav-label">{t(group.label)}</span>
                <Icon name="chevron" size={12} />
              </button>
              <div
                className="nav-group-items"
                id={`nav-${group.id}`}
                hidden={!isCollapsed && groupCollapsed}
              >
                {items
                  .filter(
                    (item) =>
                      allModules || !item.advanced || item.id === activeItemId,
                  )
                  .map((item) => {
                    const isActive =
                      page === item.id ||
                      (activeItemId === item.id && page !== "object");
                    return (
                      <a
                        key={item.id}
                        onClick={closeDrawer}
                        href={`#/${item.id}`}
                        className={`nav-item ${isActive || activeItemId === item.id ? "active" : ""}`}
                        aria-current={
                          activeItemId === item.id ? "page" : undefined
                        }
                        aria-label={t(item.label)}
                        title={t(item.label)}
                      >
                        <Icon name={item.icon} />
                        <span className="nav-item-label">{t(item.label)}</span>
                        {item.id === "datasets" && (
                          <span className="nav-count">{datasets.length}</span>
                        )}
                        {item.id === "approvals" && (
                          <span
                            className="nav-count"
                            aria-label={t("workingCount", { count: pending })}
                            data-pending-count={pending}
                          >
                            {pending}
                          </span>
                        )}
                      </a>
                    );
                  })}
              </div>
            </div>
          );
        })}
      </nav>
      {isDrawer && <ActorBadge identity={identity} />}
      <div className="sidebar-bottom">
        <div
          className="local-note"
          title={t(error ? "apiUnavailable" : "localRuntime")}
        >
          <span className={error ? "status-dot offline" : "status-dot"} />
          <strong>{t(error ? "apiUnavailable" : "localRuntime")}</strong>
        </div>
        <div className="sidebar-footer">
          <span>{t("datakeel")}</span>
          <span>{`v${version}`}</span>
        </div>
      </div>
    </aside>
  );
  if (!isDrawer) return menu;
  return (
    <>
      <button
        className="nav-open"
        type="button"
        aria-label={t("mainNavigation")}
        aria-haspopup="dialog"
        onClick={(event) => {
          event.currentTarget.focus();
          drawer.current?.showModal();
        }}
      >
        <Icon name="menu" size={19} />
      </button>
      <dialog
        className="nav-drawer"
        ref={drawer}
        aria-label={t("mainNavigation")}
        closedby="any"
      >
        {menu}
      </dialog>
    </>
  );
}
