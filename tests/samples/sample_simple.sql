-- Sélection simple de clients actifs avec leurs ventes.
SELECT
    c.id,
    c.email,
    v.montant
FROM clients c
JOIN ventes v ON v.client_id = c.id
WHERE c.actif = true
  AND v.date > '2025-01-01';
