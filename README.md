# Artist Corner Hub

## Overview

Artist Corner Hub is a platform designed to help digital artists showcase their work, build their portfolios, and connect with potential clients. The project aims to create a space where artists can share their creativity, gain visibility, and explore opportunities to grow professionally.

The platform focuses on making it easier for artists to present their work in an organized and accessible way while helping potential clients discover artists whose styles and skills match their needs.

## Project Purpose

The purpose of Artist Corner Hub is to provide digital artists with a dedicated platform to showcase their artwork and connect with people interested in their services.

Many artists use different platforms to share their work, but having a space focused on portfolios and artistic services can make it easier to organize their projects and reach potential clients.

## Main Features

The planned features of Artist Corner Hub include:

- **Artist Profiles:** Allow artists to create profiles and introduce themselves, their skills, and their artistic interests.
- **Digital Portfolios:** Provide a space for artists to showcase their artwork and previous projects.
- **Artwork Categories:** Organize artwork into categories to make browsing easier.
- **Artist Discovery:** Help users explore different artists and their creative styles.
- **Client Connections:** Support connections between artists and potential clients interested in their work.

These features may evolve as the project develops and requirements are defined.

## Implemented Application Functionality

### Portfolio Management

Authenticated artists can upload artwork after creating an artist profile and
view their artwork on their portfolio page. The portfolio can be filtered by
artwork category.

### Artist Q&A

Authenticated visitors can open an artist's Q&A page and submit questions.
Artists can review questions on their own profile and post responses; only the
profile's owner can answer its questions.

### Commission Requests

Artist profiles have a public page that visitors can access without signing in.
Visitors can submit a commission request from that page without creating an
account. The request includes the client's contact details, title, description,
and optional budget.

Authenticated artists can review requests for their own account in the
dashboard and update their statuses. The available statuses are **Pending**,
**Accepted**, **In Progress**, **Completed**, and **Declined**.

### Security

Login is required for artist dashboard access, portfolio management, and Q&A
interactions. Commission request listings and status changes are restricted to
the owning artist; public profile viewing and commission request submission do
not require an account. Status updates require a session-bound CSRF token.

The Flask session signing key is configured with the `FLASK_SECRET_KEY`
environment variable. See [Flask session secret](#flask-session-secret) for
setup instructions and the local-development fallback behavior.

## Target Audience

Artist Corner Hub is designed for:

- Digital artists who want to showcase their work.
- Artists who are building their professional portfolios.
- Freelancers looking for potential clients.
- People interested in discovering and commissioning digital artwork.

## Project Goals

The main goals of this project are to:

- Create an organized and accessible platform for digital artists.
- Help artists present their work professionally.
- Improve the visibility of independent artists.
- Make it easier for potential clients to discover artistic talent.
- Develop a functional and user-friendly application.

## Technologies

The technologies and tools used to develop this project will be documented as they are selected and implemented.

## Development

Artist Corner Hub is currently under development as part of a Senior Project.

The project requirements, design, and implementation will evolve throughout the development process.

### Flask session secret

The application reads its Flask session signing key from the `FLASK_SECRET_KEY`
environment variable. For local development in PowerShell, generate and set a
random key before starting the application:

```powershell
$env:FLASK_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(48))")
python app.py
```

When the variable is unset, the app generates a temporary random key so local
development still works. Sessions signed with that temporary key will be
invalidated after a restart and will not work consistently across multiple
workers. Set the same securely generated key through the deployment
environment or secret manager for every production worker. Do not commit the
key to the repository. Configured keys must contain at least 32 characters.

## Repository

This repository contains the source code, documentation, and other resources related to the development of Artist Corner Hub.

## Favorite Quotes

### Danielle Acosta

> "I am not afraid of storms, for I am learning how to sail my ship."
>
> — Louisa May Alcott, *Little Women*

### Gideon Agbavor

> "You won't fail if your faith does not fail."