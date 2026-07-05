# Contributing guidelines

As a contributor, please follow these guidelines when contributing to this repository.

## Table of contents

- [Code of conduct](#code-of-conduct)
- [Support](#support)
- [Security](#security)
- [Versioning policy](#versioning-policy)
- [Git branching strategy](#git-branching-strategy)
- [Submission guidelines](#submission-guidelines)
  - [Reporting a bug](#reporting-a-bug)
  - [Requesting a feature](#requesting-a-feature)
  - [Submitting a merge request](#submitting-a-merge-request)
    - [Addressing review feedback](#addressing-review-feedback)
- [Coding rules](#coding-rules)
  - [Use of AI agents](#use-of-ai-agents)
- [Commit message format](#commit-message-format)
  - [Commit message header](#commit-message-header)
    - [Type](#type)
    - [Scope](#scope)
    - [Summary](#summary)
  - [Commit message body](#commit-message-body)
  - [Commit message footer](#commit-message-footer)
- [Nomenclature guidelines](#nomenclature-guidelines)
- [Changelog](#changelog)

## Code of conduct

Help us keep this project open and inclusive. Please read and follow our [code of conduct](CODE_OF_CONDUCT.md).

## Support

Do not open issues for general support questions, as we want to reserve the issue tracker for bug reports and feature requests.
Instead, use the project's support channel for support-related questions.

## Security

If you believe you have found a security vulnerability in this repository, we encourage you to follow our [security guidelines](SECURITY.md).

## Versioning policy

We manage versioning using Git [tags](https://git-scm.com/docs/git-tag). The version number must comply with the [Semantic Versioning](https://semver.org/spec/v2.0.0.html) specification.

## Git branching strategy

We use git-flow, which is a branch-based workflow. You can read details about the motivation, principles, and how to use it in the [blog post from the original creator](https://nvie.com/posts/a-successful-git-branching-model/).

## Submission guidelines

### Reporting a bug

If you find a bug in the source code, you can help us by submitting an issue, but before that, please search the issue tracker. An issue for your problem might already exist, and the discussion might include readily available workarounds.

Please provide as much detail as possible. This allows us to quickly confirm a bug, ensure that we are fixing the right problem, and avoid going back and forth with you over additional questions.

### Requesting a feature

You can request a new feature by submitting an issue, but before that, please search the issue tracker. An issue for your feature request might already exist.

Please provide as much detail as possible.

If you would like to implement a new feature, please consider the size of the change in order to determine the appropriate next steps:

- For a major feature, first open an issue and outline your proposal so that it can be discussed. This process allows us to better coordinate our efforts, prevent duplication of work, and help you to craft the change so that it is successfully accepted into the project. Please note that adding a new topic to the documentation, or significantly rewriting a topic, counts as a major feature.

- Small features can be implemented and directly submitted as a merge request.

### Submitting a merge request

Merge requests are the way changes are made to the code, documentation, and dependencies in the repository.

Please avoid introducing new dependencies to this repository without consulting the team. New dependencies can be very helpful but also introduce new security and privacy issues, complexity, and impact total application size. Adding a new dependency should provide significant value to the product with the minimum possible risk. Also, all the dependencies used must have an open source license.

Before you submit a merge request, consider the following guidelines:

1. Search the merge request tracker for an open or closed merge request that relates to your submission. We don't want to duplicate existing efforts.

2. Ensure that, if applicable, an issue describes the problem you're fixing or documents the design for the feature you'd like to add. Discussing the design upfront helps to ensure that we're ready to accept your work.

3. [Sign](https://git-scm.com/book/en/v2/Git-Tools-Signing-Your-Work) your commits with your GPG key before sending a merge request. Tags and pushes must also be signed.

4. Create a new [branch](https://git-scm.com/docs/git-branch) from the appropriate base branch following our git-flow strategy.

5. Make your changes on that branch and keep it focused on a single feature, fix, or documentation update, following our [coding rules](#coding-rules).

6. Compile, run the full test suite, and ensure that all tests pass.

7. Commit your changes using a descriptive commit message that follows our [commit message format](#commit-message-format).

8. [Push](https://git-scm.com/docs/git-push) your branch to the repository.

9. Open a merge request against the appropriate target branch.

#### Addressing review feedback

If we ask for changes during code reviews, then:

1. Make the necessary updates to the code in your branch or reply to the code review comments with another message explaining your point of view if you think we are missing something.

2. Re-run the full test suite to ensure that all tests are still passing.

3. Create one or more new commits for the requested changes and push them to the same branch associated with the merge request.

## Coding rules

To ensure consistency throughout the source code, keep these rules in mind as you are working:

- If the proposed change alters code (as opposed to only documentation for example), adds a new feature or fixes a bug, the merge request should include one or more tests to ensure that the application does not regress in the future.
- All public API methods should be documented. Documentation of private methods may also be useful.

### Use of AI agents

The use of AI agents and other AI-assisted development tools is allowed in this repository, provided that they are used under direct developer supervision.

Contributors must not use AI tools in an unattended manner to generate, modify, or submit code, documentation, tests, configuration, or any other project artifact. Any form of unsupervised AI-driven contribution is not permitted.

When using AI assistance, the developer remains fully responsible for the contribution and must:

- review every change proposed or produced by the AI before applying it;
- verify that each change is correct, necessary, secure, and consistent with this repository's standards;
- run the relevant checks, builds, and tests as appropriate for the change;
- ensure that licensing, confidentiality, privacy, and security requirements are respected.

AI tools must not create, sign, or submit commits, tags, pushes, merge requests, or any other repository action reserved to a human contributor. All commits must be reviewed, authored, and signed by a developer.

## Commit message format

We have very precise rules for how our Git commit messages must be formatted. This format makes the commit history easier to read.

Each commit must represent a single logical change. Unrelated changes must be split into separate commits. Supporting updates, such as tests, documentation, or refactoring that are necessary for the same logical change, may be included in the same commit.

Each commit message consists of a mandatory `header` and, when needed, a `body` and `footer`.

```
<header>
<BLANK LINE>
<body>
<BLANK LINE>
<footer>
```

The `header` is mandatory and must conform to the [commit message header](#commit-message-header) format.

The `body` is mandatory for commits whose purpose is not self-explanatory from the header alone. When present, it must conform to the [commit message body](#commit-message-body) format.

The `footer` is optional. When present, it must conform to the [commit message footer](#commit-message-footer).

### Commit message header

```
<type>(<scope>): <summary>
<type>(<scope>)!: <summary>
```

The `<type>` and `<summary>` fields are mandatory, the `<scope>` field is optional.

A breaking change may be indicated in the header by appending `!` immediately after the type or scope and before the colon, for example `feat(api)!: remove legacy endpoint`.

#### Type

Must be one of the following:

- `build`: Changes that affect the build system or external dependencies.
- `chore`: Other changes that don't modify source or test files.
- `ci`: Changes to our CI configuration files and scripts.
- `docs`: Documentation only changes.
- `feat`: A new feature.
- `fix`: A bug fix.
- `perf`: A code change that improves performance or measures it.
- `refactor`: A code change that does not fix a bug or add a feature, but rather restructures existing code.
- `revert`: Reverts a previous commit.
- `test`: Adding missing tests or correcting existing tests.

#### Scope

The scope should be the name of the module affected.

#### Summary

Use the summary field to provide a succinct description of the change:

- Use the imperative, present tense.
- Don't capitalize the first letter.
- Don't write a period at the end.
- Don't exceed 64 characters.

### Commit message body

Just as in the summary, use the imperative, present tense.

Explain the motivation for the change in the commit message body. The body should explain why you are making the change. You can include a comparison of the previous behavior with the new behavior in order to illustrate the impact of the change.

### Commit message footer

The footer can contain information about breaking changes and deprecations and is also the place to reference issues and other merge requests that this commit closes or is related to.

The breaking change section should start with the phrase "BREAKING CHANGE: " followed by a summary of the breaking change, a blank line, and a detailed description of the breaking change that also includes migration instructions. The `!` marker and the `BREAKING CHANGE: ` section may be used together.

Similarly, the deprecation section should start with "DEPRECATED: " followed by a short description of what is deprecated, a blank line, and a detailed description of the deprecation that also mentions the recommended update path.

## Nomenclature guidelines

To have a common nomenclature across all elements of the architecture, we must follow a common specification for naming our variables, functions, data schemas, and modules. To achieve this goal, we should follow the vocabulary proposed by the [Schema.org](https://schema.org/) community as closely as possible.

## Changelog

To make it easier for users and contributors to see precisely what notable changes have been made between each version of the project, we maintain a changelog in the [CHANGELOG.md file](CHANGELOG.md).

This changelog follows the format proposed by the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) community.
