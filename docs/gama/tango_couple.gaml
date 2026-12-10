/**
* Name: Tango couple
* Description: Two physical robots dance a tango together, driven by GAMA through the Tango middleware.
*
*   The couple is one object: a centre that travels around the floor (the "ronda", counter-clockwise),
*   an orientation, and a distance between the partners. The choreography is a list of figures; each
*   figure says how the couple moves for a few seconds:
*
*     caminata  the couple walks along the ronda, the follower in front of the leader
*     giro      the partners turn around each other (around the couple's centre)
*     ocho      the leader marks time while the follower draws a figure of eight in front of him
*     pausa     both stand still, facing the line of dance
*
*   From the couple, GAMA computes where each robot should be at every moment (its target, drawn as a
*   ring) and steers each robot towards it (speed and heading on /tango/requests, the middleware turns
*   them into wheel commands). The two robots stay synchronised by the choreography's clock: it only
*   runs while both robots are close to their targets. If one lags (slower wheels, a bump, a lost tag)
*   the music waits for it, and the other robot holds its position.
*
*   This is leader-follower formation control, the same idea as robots driving in convoy or carrying
*   an object together: a shared reference trajectory, each robot tracking its own place in it, a
*   common clock, and a minimum distance that is never crossed.
*
*   Safety: closer than 'min_gap' to its partner, a robot never moves towards it and steps back a
*   little (it may still slide sideways to reach its place); the middleware stops both robots when
*   GAMA goes silent (safety.request_timeout) and a robot whose tag is lost.
*
*   Coordinates are GAMA's: the world is 100 x 100, origin at the top left, y pointing down, headings in
*   degrees (0 = east, clockwise on screen). The middleware maps this world onto the field
*   (logical.width / logical.height = 100 in its configuration). Needs the ROS 2 plugin for GAMA
*   (https://github.com/projet-tango/gama.plugin.ros) and the same ROS_DOMAIN_ID as the middleware.
* Tags: ros, ros2, robots, tango, formation, choreography
*/
model tango_couple

global {
	// ------------------------------------------------------------------ world (must match the middleware)
	float world_size <- 100.0;
	geometry shape <- envelope(square(world_size));

	// ------------------------------------------------------------------ the couple
	string leader_name <- "robot1";
	string follower_name <- "robot2";
	point floor_centre <- {50.0, 50.0};
	float ronda_rx <- 28.0;          // the ronda: an ellipse around the floor's centre (GAMA units)
	float ronda_ry <- 22.0;
	float embrace <- 18.0;           // distance between the partners
	float min_gap <- 12.0;           // never closer than this (centre to centre)
	float tempo <- 1.0;              // 1 = as written below, 0.5 = twice slower

	// the choreography, played in a loop: one column per figure
	//   caminata: amount = degrees travelled along the ronda
	//   giro:     amount = degrees the couple turns (negative = the other way)
	//   ocho:     amount = width of the eight (GAMA units)
	//   pausa:    amount unused
	list<string> figures <- ["caminata", "giro",  "caminata", "ocho", "caminata", "giro",   "pausa", "caminata", "ocho", "pausa"];
	list<float> durations <- [6.0,       8.0,     6.0,        9.0,    6.0,        8.0,      2.0,     6.0,        9.0,    2.0];   // seconds
	list<float> amounts <-   [50.0,      360.0,   50.0,       8.0,    50.0,       -360.0,   0.0,     30.0,       8.0,    0.0];
	float loop_duration <- sum(durations);
	float arc_per_loop <- 0.0;       // degrees of ronda per loop of the choreography (computed at init)

	// ------------------------------------------------------------------ steering
	float max_speed <- 10.0;         // GAMA units per second (100 units = the width of the field)
	float k_track <- 0.9;            // how hard a robot closes the gap to its target (1/s)
	float in_step <- 4.0;            // a robot this close to its target is "in step"
	float slack <- 6.0;              // beyond in_step + slack, the music stops until it catches up

	// ------------------------------------------------------------------ ROS
	string ns <- "/tango";
	ros_node node <- ros_node("gama_tango_couple");
	ros_topic requests_topic <- ros_topic(ns + "/requests", "std_msgs/msg/String");
	ros_topic state_topic <- ros_topic(ns + "/robots/state", "std_msgs/msg/String");
	ros_publisher requests <- ros_publisher(node, requests_topic);
	ros_subscription states <- ros_subscription(node, state_topic, 1);

	// ------------------------------------------------------------------ state
	string phase <- "placing";       // placing -> dancing
	float step <- 0.1 #s;
	float beat <- 0.0;               // the choreography's clock (s), runs only while both are in step
	float music_rate <- 1.0;         // 1 = the music plays, 0 = it waits for a robot
	string figure <- "";
	dancer leader;
	dancer follower;

	init {
		loop i from: 0 to: length(figures) - 1 {
			if figures[i] = "caminata" {
				arc_per_loop <- arc_per_loop + amounts[i];
			}
		}
		create dancer {
			name <- leader_name;
			role <- "leader";
			myself.leader <- self;
		}
		create dancer {
			name <- follower_name;
			role <- "follower";
			myself.follower <- self;
		}
		list<point> start <- couple_at(t: 0.0);
		leader.target <- start[0];
		follower.target <- start[1];
		leader.location <- start[0];
		follower.location <- start[1];
		float facing <- facing_at(t: 0.0);

		bool ready <- ros_wait_for_subscriber(requests, 3000);
		if !ready {
			write "Nobody listens on " + ns + "/requests: is the middleware running, with the same ROS_DOMAIN_ID?";
		}
		// both partners to their starting marks, facing the line of dance
		map<string, unknown> targets <- [
			leader_name::["x"::start[0].x, "y"::start[0].y, "heading"::facing],
			follower_name::["x"::start[1].x, "y"::start[1].y, "heading"::facing]
		];
		bool sent <- ros_publish(requests, ["data"::to_json(["place"::targets])]);
		write "Placement requested: " + targets;
	}

	// ------------------------------------------------------------------ the choreography, as geometry
	float ease(float p) {
		// 0 -> 1 with zero speed at both ends: the couple marks each figure, never jerks
		return (1.0 - cos(180.0 * max([0.0, min([1.0, p])]))) / 2.0;
	}

	point ronda_point(float theta) {
		// counter-clockwise on screen (y points down)
		return floor_centre + {ronda_rx * cos(theta), -ronda_ry * sin(theta)};
	}

	float ronda_heading(float theta) {
		return atan2(-ronda_ry * cos(theta), -ronda_rx * sin(theta));
	}

	// the couple at choreography time t: [theta on the ronda, turn of the couple, ocho phase, ocho width, figure]
	list couple_state(float t) {
		int loops <- int(floor(t / loop_duration));
		float rest <- t - loops * loop_duration;
		float theta <- 270.0 + loops * arc_per_loop;   // start at the bottom of the floor, walking to the right
		float turn <- 0.0;
		float ocho_phase <- 0.0;
		float ocho_width <- 0.0;
		string fig <- figures[0];
		loop i from: 0 to: length(figures) - 1 {
			string kind <- figures[i];
			float d <- durations[i];
			float amount <- amounts[i];
			float p <- rest >= d ? 1.0 : rest / d;
			if rest >= 0 {
				fig <- kind;
			}
			if rest > 0 {
				switch kind {
					match "caminata" { theta <- theta + amount * ease(p: p); }
					match "giro" { turn <- turn + amount * ease(p: p); }
					match "ocho" {
						if p < 1.0 {
							ocho_phase <- 360.0 * ease(p: p);
							ocho_width <- amount;
						}
					}
				}
			}
			rest <- rest - d;
			if rest < 0 {
				break;
			}
		}
		return [theta, turn, ocho_phase, ocho_width, fig];
	}

	// where each partner should be at choreography time t: [leader, follower]
	list<point> couple_at(float t) {
		list s <- couple_state(t: t);
		float theta <- float(s[0]);
		point c <- ronda_point(theta: theta);
		float facing <- ronda_heading(theta: theta) + float(s[1]);
		point u <- {cos(facing), sin(facing)};      // from the leader to the follower
		point side <- {-u.y, u.x};
		point lead <- c - u * (embrace / 2.0);
		point follow <- c + u * (embrace / 2.0);
		float w <- float(s[3]);
		if w > 0 {
			// figure of eight in front of the leader: mostly sideways, a little forward and back
			float a <- float(s[2]);
			follow <- follow + side * (w * sin(a)) + u * ((w / 3.0) * sin(2.0 * a));
		}
		return [lead, follow];
	}

	float facing_at(float t) {
		list s <- couple_state(t: t);
		return ronda_heading(theta: float(s[0])) + float(s[1]);
	}

	// ------------------------------------------------------------------ perception
	reflex read_state {
		map<string, unknown> msg <- ros_read_latest(states);
		if msg != nil {
			map<string, unknown> state <- map<string, unknown>(from_json(string(msg["data"])));
			map<string, unknown> robots_state <- map<string, unknown>(state["robots"]);
			ask dancer {
				if robots_state contains_key name {
					do update(map<string, unknown>(robots_state[name]));
				}
			}
		}
	}

	reflex wait_for_placement when: phase = "placing" {
		if dancer all_match (each.goal_status = "arrived") {
			phase <- "dancing";
			write "Both partners in place at cycle " + cycle + ": the music starts";
		} else if dancer one_matches (each.goal_status = "failed") {
			write "A partner could not reach its mark: " + ((dancer where (each.goal_status = "failed")) collect each.name);
		}
	}

	// ------------------------------------------------------------------ the beat: runs while both are in step
	reflex music when: phase = "dancing" {
		float worst <- max(dancer collect (each.visible ? each.location distance_to each.target : in_step + slack));
		music_rate <- worst <= in_step ? 1.0 : max([0.0, 1.0 - (worst - in_step) / slack]);
		float dt <- step * tempo * music_rate;
		list<point> p_now <- couple_at(t: beat);
		list<point> p_next <- couple_at(t: beat + dt);
		figure <- string(couple_state(t: beat)[4]);
		// feed-forward: how fast the target moves, in GAMA units per real second
		leader.target <- p_now[0];
		follower.target <- p_now[1];
		leader.target_velocity <- (p_next[0] - p_now[0]) / step;
		follower.target_velocity <- (p_next[1] - p_now[1]) / step;
		leader.facing <- facing_at(t: beat);
		follower.facing <- leader.facing;
		beat <- beat + dt;
	}

	// ------------------------------------------------------------------ action: one request per robot, every cycle
	reflex drive when: phase = "dancing" {
		ask dancer {
			do steer;
		}
		list<map<string, unknown>> orders <- [];
		ask dancer {
			orders <+ ["robot"::name, "speed"::wanted_speed, "heading"::wanted_heading];
		}
		bool sent <- ros_publish(requests, ["data"::to_json(["requests"::orders])]);
	}
}

species dancer {
	string role;
	bool visible <- false;
	float heading <- 0.0;            // measured, degrees, GAMA convention
	string goal_status <- "";
	point target;
	point target_velocity <- {0.0, 0.0};
	float facing <- 0.0;
	float wanted_speed <- 0.0;
	float wanted_heading <- 0.0;
	bool held <- false;              // too close to its partner: keeping its distance

	action update(map<string, unknown> s) {
		visible <- bool(s["visible"]);
		map<string, unknown> lg <- map<string, unknown>(s["logical"]);
		if bool(s["ever_seen"]) {
			location <- {float(lg["x"]), float(lg["y"])};
			heading <- float(lg["heading"]);
		}
		if s["goal"] != nil {
			goal_status <- string(map<string, unknown>(s["goal"])["status"]);
		}
	}

	// follow the target: its own motion plus a pull towards it
	action steer() {
		point v <- target_velocity + (target - location) * k_track;
		// too close to the partner: drop the part of the move that goes towards it and step back
		// a little. Sliding sideways stays allowed, so a robot that lags can still go round its
		// partner to its place (stopping it outright could freeze the couple for good).
		dancer partner <- one_of(dancer - self);
		held <- false;
		if partner != nil {
			point to_partner <- partner.location - location;
			float d <- sqrt(to_partner.x * to_partner.x + to_partner.y * to_partner.y);
			if d < min_gap and d > 0.001 {
				point u <- to_partner / d;
				float closing <- v.x * u.x + v.y * u.y;
				if closing > 0 {
					v <- v - u * closing;
				}
				v <- v - u * (k_track * (min_gap - d));
				held <- true;
			}
		}
		float n <- sqrt(v.x * v.x + v.y * v.y);
		if n < 0.6 {
			wanted_speed <- 0.0;
			wanted_heading <- facing;     // standing: face the line of dance
		} else {
			wanted_heading <- atan2(v.y, v.x);
			wanted_speed <- min([n, max_speed]);
		}
		if !visible {
			wanted_speed <- 0.0;
		}
	}

	aspect default {
		rgb c <- #lightgray;
		if visible {
			c <- role = "leader" ? #black : #crimson;
		}
		if phase = "dancing" and target != nil {
			draw circle(2.6) at: target color: #transparent border: c;
			draw line([location, target]) color: c;
		}
		draw circle(3.5) color: c border: #black;
		draw line([location, location + {cos(heading) * 5.5, sin(heading) * 5.5}]) color: #white width: 2;
		draw (held ? name + " (keeping its distance)" : name) at: location + {-4.0, -5.5} color: #black font: font("SansSerif", 12, #bold);
	}
}

experiment couple type: gui {
	// GAMA must run in real time: the robots move in the real world
	float minimum_cycle_duration <- 0.1;
	parameter "Leader robot" var: leader_name;
	parameter "Follower robot" var: follower_name;
	parameter "Tempo (1 = as written)" var: tempo min: 0.2 max: 1.5;
	parameter "Distance between partners" var: embrace min: 12.0 max: 30.0;
	parameter "Minimum distance" var: min_gap min: 6.0 max: 25.0;
	parameter "Top speed (units/s)" var: max_speed min: 2.0 max: 20.0;

	output {
		display "Dance floor" type: 2d background: #white {
			graphics "floor" {
				draw shape color: #whitesmoke border: #gray;
				// the ronda, for reference
				list<point> pts <- [];
				loop a from: 0 to: 72 {
					pts <+ ronda_point(theta: a * 5.0);
				}
				draw line(pts) color: #lightgray;
				if leader != nil and follower != nil {
					draw line([leader.location, follower.location]) color: music_rate < 1.0 ? #orange : #gray width: 1.5;
				}
				string caption <- figure;
				if phase = "placing" {
					caption <- "placing the partners";
				} else if music_rate < 1.0 {
					caption <- figure + "  (the music waits)";
				}
				draw caption at: {3.0, 5.0} color: #black font: font("SansSerif", 16, #bold);
			}
			species dancer aspect: default;
		}
		monitor "Phase" value: phase;
		monitor "Figure" value: figure;
		monitor "Beat (s)" value: beat with_precision 1;
		monitor "Music" value: music_rate with_precision 2;
		monitor "Distance between partners" value: (leader.location distance_to follower.location) with_precision 1;
	}
}
