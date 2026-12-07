---
specId: ADR-006
title: Pause the Native UI and Trial the Upstream iOS App
status: accepted
creationDate: 2026-12-07
lastUpdateDate: 2026-12-07
relatedSpecs: [ADR-001, ADR-005]
---

# Pause the Native UI and Trial the Upstream iOS App

## Approval

Lei decided this in a Claude project thread on 2026-12-07, after using both apps
on the iPad. He agreed to send improvements upstream instead of rebuilding them
here, and said he will not push this project forward for now.

## Context

[ADR-001](ADR-001-native-experience-and-upstream-ownership.md) chose a native
SwiftUI client (`native-ios-app/`) because no usable upstream iOS client existed.
On 2026-12-07 the upstream iOS build of `9805d3d37` ran on Lei's iPad Air 5. Lei
found its interface better than he expected.

The native client has a recurring cost:

- Each upstream integration needs `engine-ios` adaptations. The 2026-11-30
  integration (#152) needed two.
- Several native features re-implement upstream capabilities: source
  management, search, shelf groups. Chinese UI text is one example: upstream
  ships 1,635 Chinese strings, and the native client had one.

The upstream iOS UI language follows the iPad system or per-app language setting
(Settings → app → Language). Upstream has no in-app switch on iOS
(`PlatformCapabilities.languageSwitchSupported = false`).

## Decision

1. Stop new feature work in `native-ios-app/`. Keep the code and its CI gate; do
   not delete it.
2. Read with the upstream iOS app day to day. Collect concrete problems.
3. Send each problem upstream (`huajideshutiao/legado`) as an issue or a small
   PR. Lei approves the text of each issue or PR before it is posted.
4. Fix in this fork only what upstream declines and Lei still needs. Record each
   such change in the [fork patch ledger](../../agents/fork-patches.md).

Upstream integration under [ADR-005](ADR-005-upstream-integration-cadence.md)
continues unchanged.

## Consequences

- A native UI feature or UI change needs Lei's explicit decision that reopens
  this ADR. A bug fix that keeps the native app usable does not.
- Native-only capabilities stay as they are, without further work: iPad
  two-page landscape, TextKit layout and in-chapter find.
- Revisit after the trial, with Lei's list of problems and upstream's responses.
