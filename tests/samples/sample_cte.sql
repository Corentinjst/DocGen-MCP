-- Calcul du chiffre d'affaires par client à partir des clients actifs.
WITH
-- Clients actifs au statut conforme
clients_actifs AS (
    SELECT id, email
    FROM clients
    WHERE actif = true
),
-- Agrégation du CA par client
ca_par_client AS (
    SELECT
        ca.id,
        SUM(v.montant) AS ca_total,
        COUNT(v.id) AS nb_ventes
    FROM clients_actifs ca
    JOIN ventes v ON v.client_id = ca.id
    GROUP BY ca.id
    HAVING SUM(v.montant) > 100
)
SELECT
    id,
    ca_total,
    CASE WHEN ca_total > 1000 THEN 'gold' ELSE 'silver' END AS segment,
    COALESCE(nb_ventes, 0) AS nb_ventes
FROM ca_par_client;
