---
id: KB-SQL
title: 慢 SQL 改写规范
---

## 只取需要的列

避免 SELECT *。只返回业务需要的列可以减少回表列数量、网络传输和临时表体积，也更容易利用覆盖索引。需要 JOIN 多表时，明确列出每张表需要的字段。

## JOIN 关联列必须建索引

被驱动表的关联列必须存在可用索引，否则每一次外表匹配都会触发被驱动表全表扫描，代价随数据量线性放大。例如 orders JOIN order_items ON order_items.order_id = orders.id 时，order_items(order_id) 必须有索引；同时外表应按过滤后结果集较小的表驱动大表。

## ORDER BY 利用索引顺序

如果 WHERE 等值条件与 ORDER BY 列能组成同一个联合索引，数据库可以按索引顺序直接读取，避免额外排序（执行计划中不出现 USE TEMP B-TREE FOR ORDER BY）。索引列顺序应让等值列在前、排序列紧随其后。否则数据库需要对全部候选行排序后再取 LIMIT，深分页时代价更高。

## 深分页与游标

LIMIT offset, size 在 offset 很大时需要先丢弃大量行。线上优先使用基于上一页最后一条记录主键或排序键的游标分页（WHERE id < :last_id ORDER BY id DESC LIMIT 20），把“丢弃 N 行”变成“定位后读取 20 行”。
