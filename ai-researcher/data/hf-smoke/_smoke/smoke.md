# Strapi Middleware and REST API Smoke Test

Strapi is a headless CMS. Custom middleware in Strapi is registered in `config/middlewares.js`. Middleware runs before controllers and can modify requests and responses. See the [Strapi middleware guide](https://docs.strapi.io/dev-docs/configurations/middlewares).

## Content Types and REST API

A content type defines the fields of an entry. The REST API exposes endpoints under `/api/<content-type>`. The [Strapi REST API guide](https://docs.strapi.io/dev-docs/api/rest) documents filtering, population, and pagination of responses.

## Middleware and Plugin Configuration

Plugins such as the ImageKit plugin register middleware that transforms uploaded media. The router dispatches each request to a controller, and policies validate access before the controller runs. Custom controllers and services extend the default REST API behavior.
