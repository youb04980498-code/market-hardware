# UnoPim with the official Digital Asset Management module (unopim/dam, MIT).
# The same recipe extends both pinned upstream images (web and queue): DAM jobs
# run on the queue worker, so both must ship the same code.
ARG BASE_IMAGE
# The queue image ships without Composer: take it from the pinned web image.
ARG COMPOSER_SOURCE=webkul/unopim@sha256:733a1ac27259acd59a9542eefbde1417edfc1920458b52dcc7fa1fd09f03ca50
FROM ${COMPOSER_SOURCE} AS composer

FROM ${BASE_IMAGE}

ARG DAM_VERSION=3.1.1

COPY --from=composer /usr/bin/composer /usr/local/bin/composer

WORKDIR /var/www/html

# Minimal update: only unopim/dam and its new dependencies are resolved, the
# rest of composer.lock stays as published upstream.
RUN COMPOSER_HOME=/tmp/composer composer require "unopim/dam:${DAM_VERSION}" \
        --no-interaction --no-scripts --no-progress --update-no-dev --prefer-dist --optimize-autoloader \
    && php artisan package:discover --no-interaction \
    && php artisan vendor:publish --tag=dam-config --force --no-interaction \
    && rm -rf /tmp/composer \
    && chown -R www-data:www-data bootstrap/cache public/themes/dam
