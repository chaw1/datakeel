// Copyright 2026 Datakeel contributors
// SPDX-License-Identifier: Apache-2.0

//! Lossless Hamming search that never enumerates pairs within one partition.

use rayon::prelude::*;

use crate::kernel::{Segment, segments};

type Entry = (u64, u64, usize);
type Pair = (usize, usize, u32);

fn bucket_pairs(
    hashes: &[u64],
    group: &[Entry],
    threshold: u32,
    previous: &[Segment],
) -> Vec<Pair> {
    // Partition runs are contiguous inside each segment bucket. Comparing only each
    // run's suffix avoids quadratic work when a large bucket belongs to one split.
    let mut runs = Vec::new();
    let mut start = 0;
    while start < group.len() {
        let mut end = start + 1;
        while end < group.len() && group[end].1 == group[start].1 {
            end += 1;
        }
        if end < group.len() {
            runs.push((&group[start..end], &group[end..]));
        }
        start = end;
    }
    runs.par_iter()
        .flat_map_iter(|&(lefts, rights)| {
            lefts.iter().flat_map(move |&(_, _, left)| {
                rights.iter().filter_map(move |&(_, _, right)| {
                    let distance = (hashes[left] ^ hashes[right]).count_ones();
                    if distance > threshold
                        || previous
                            .iter()
                            .any(|prior| prior.key(hashes[left]) == prior.key(hashes[right]))
                    {
                        return None;
                    }
                    Some((left.min(right), left.max(right), distance))
                })
            })
        })
        .collect()
}

fn segment_pairs(
    hashes: &[u64],
    partitions: &[u64],
    threshold: u32,
    segment: Segment,
    previous: &[Segment],
) -> Vec<Pair> {
    let mut index: Vec<Entry> = hashes
        .iter()
        .enumerate()
        .map(|(index, &hash)| (segment.key(hash), partitions[index], index))
        .collect();
    index.sort_unstable();
    let mut groups = Vec::new();
    let mut start = 0;
    while start < index.len() {
        let mut end = start + 1;
        while end < index.len() && index[end].0 == index[start].0 {
            end += 1;
        }
        if index[start].1 != index[end - 1].1 {
            groups.push(&index[start..end]);
        }
        start = end;
    }
    groups
        .par_iter()
        .flat_map_iter(|group| bucket_pairs(hashes, group, threshold, previous))
        .collect()
}

pub(crate) fn pairs(hashes: &[u64], partitions: &[u64], threshold: u32) -> Vec<Pair> {
    if partitions
        .iter()
        .all(|value| Some(value) == partitions.first())
    {
        return Vec::new();
    }
    let segments = if threshold == 64 {
        vec![Segment { offset: 0, mask: 0 }]
    } else {
        segments(threshold)
    };
    let mut output: Vec<Pair> = segments
        .par_iter()
        .enumerate()
        .flat_map_iter(|(index, &segment)| {
            segment_pairs(hashes, partitions, threshold, segment, &segments[..index])
        })
        .collect();
    output.sort_unstable();
    output
}

#[cfg(test)]
mod tests {
    use super::pairs;

    fn brute(hashes: &[u64], partitions: &[u64], threshold: u32) -> Vec<(usize, usize, u32)> {
        (0..hashes.len())
            .flat_map(|left| {
                (left + 1..hashes.len()).filter_map(move |right| {
                    let distance = (hashes[left] ^ hashes[right]).count_ones();
                    (partitions[left] != partitions[right] && distance <= threshold)
                        .then_some((left, right, distance))
                })
            })
            .collect()
    }

    #[test]
    fn empty_single_and_one_partition_inputs_have_no_pairs() {
        assert!(pairs(&[], &[], 64).is_empty());
        assert!(pairs(&[0], &[7], 64).is_empty());
        assert!(pairs(&vec![0; 100_000], &vec![7; 100_000], 8).is_empty());
    }

    #[test]
    fn identical_hashes_keep_only_cross_partition_pairs_in_input_order() {
        let hashes = [7; 6];
        let partitions = [u64::MAX, 0, 4, u64::MAX, 0, 4];
        for threshold in [0, 1, 8, 63, 64] {
            assert_eq!(
                pairs(&hashes, &partitions, threshold),
                brute(&hashes, &partitions, 0)
            );
        }
    }

    #[test]
    fn threshold_boundaries_keep_direct_cross_prefix_neighbors() {
        let hashes = [0, 1 << 63, (1 << 63) | 255, u64::MAX];
        let partitions = [2, 1, 0, 2];
        for threshold in 0..=64 {
            assert_eq!(
                pairs(&hashes, &partitions, threshold),
                brute(&hashes, &partitions, threshold)
            );
        }
    }

    #[test]
    fn every_threshold_matches_brute_force_with_interleaved_partitions() {
        let mut state = 0x1234_5678_9abc_def0u64;
        let mut hashes = Vec::new();
        for _ in 0..32 {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            hashes.extend([state, state ^ 0xff, state]);
        }
        let partitions: Vec<u64> = (0..hashes.len()).map(|index| (index % 3) as u64).collect();
        for threshold in 0..=64 {
            assert_eq!(
                pairs(&hashes, &partitions, threshold),
                brute(&hashes, &partitions, threshold)
            );
        }
    }
}
