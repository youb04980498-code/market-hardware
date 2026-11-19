<?php
// Product grid of the UnoPim admin for the Market Hardware catalogue. Idempotent; product values untouched.
// - "usable in grid" (not exposed by the REST API) on the DAM image and the published identity attributes;
// - a shared saved view showing the DAM image instead of UnoPim's demo `image`/`name` columns,
//   which Market Hardware products never fill (they use mh_images / mh_name).
// Prints {"enabled": n, "view": "created" | "updated" | "missing"}; "missing" until product visuals are imported.
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

use Illuminate\Support\Facades\DB;

const VIEW_NAME = 'Market Hardware : photos';
$codes = ['mh_images', 'mh_name', 'mh_brand', 'mh_category', 'mh_price_cents'];
$repository = app(Webkul\Attribute\Repositories\AttributeRepository::class);
if (! $repository->findOneByField('code', 'mh_images')) {
    echo json_encode(['enabled' => 0, 'view' => 'missing']);
    exit(0);
}
$enabled = 0;
foreach ($codes as $code) {
    $attribute = $repository->findOneByField('code', $code);
    if ($attribute && ! $attribute->usable_in_grid) {
        $attribute->usable_in_grid = true;
        $attribute->save();
        $enabled++;
    }
}

// Owner: the first human administrator (API integration accounts have no role).
$owner = DB::table('admins')->whereNotNull('role_id')->orderBy('id')->value('id');
$payload = [
    'filters'             => [],
    'activeFilterIndices' => ['sku', 'parent', 'attribute_family', 'type', 'categories', 'created_at', 'updated_at'],
    'columns'             => ['sku', 'mh_images', 'mh_name', 'mh_brand', 'mh_price_cents', 'attribute_family', 'status'],
    'sort'                => ['column' => 'sku', 'order' => 'asc'],
    'perPage'             => 25,
    'channel'             => DB::table('channels')->orderBy('id')->value('code'),
    'locale'              => 'en_US',
];
$exists = DB::table('product_grid_views')->where(['admin_id' => $owner, 'name' => VIEW_NAME])->exists();
DB::table('product_grid_views')->updateOrInsert(
    ['admin_id' => $owner, 'name' => VIEW_NAME],
    ['is_shared' => true, 'payload' => json_encode($payload, JSON_THROW_ON_ERROR),
     'updated_at' => now(), 'created_at' => now()]
);
echo json_encode(['enabled' => $enabled, 'view' => $exists ? 'updated' : 'created']);
