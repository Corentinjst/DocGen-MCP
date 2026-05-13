{{ config(materialized='table') }}

SELECT
    c.id,
    c.email,
    co.role
FROM {{ ref('clients') }} c
JOIN {{ source('crm', 'comptes') }} co USING (id)
WHERE c.actif = true;
