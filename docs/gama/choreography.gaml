/**
* Name: Choreography
* Description: Two physical robots dance a tango together: GAMA writes the choreography, the robots are
*              agents of the ros_moving skill, and the Tango middleware does the driving.
*
*   Who does what:
*   - GAMA decides where each partner should be. The couple is one object: a centre that travels
*     around the floor (the "ronda", counter-clockwise), an orientation and a distance between the
*     partners. The choreography is a list of figures; each one says how the couple moves for a few
*     seconds:
*       caminata  the couple walks along the ronda, the follower in front of the leader
*       giro      the partners turn around each other
*       ocho      the leader marks time while the follower draws a figure of eight in front of him
*       pausa     both stand still
*   - Each robot is an agent of the ros_moving skill. Every step, 'goto' aims it at its place. The skill
*     reads where the robot really is on the pose topic the middleware publishes
*     (/tango/robots/<name>/pose), and sends a velocity command to the middleware
*     (/tango/robots/<name>/cmd_vel).
*   - The middleware does the exact control. It turns the velocity command into wheel commands with each
*     robot's calibration, checks the turn rate against the camera, and stops a robot that GAMA no longer
*     drives, whose tag is lost, or that leaves the field. It also keeps the robots apart
*     (safety.min_distance): a robot never drives towards its partner when they are too close.
*   - The two robots stay in step through the choreography's clock. It only runs while both robots are
*     close to their places; if one lags, the music waits for it.
*
*   This is leader-follower formation: a shared reference, one place per robot, a common clock. It is
*   the same scheme as robots driving in convoy or carrying an object together.
*
*   At start-up, GAMA reads the field from the middleware (/tango/world/state): its size in metres sets
*   the world, and the world is placed on the middleware's frame. The middleware then brings both robots
*   to their starting marks ({"place": ...} on /tango/requests), and the dance begins.
*
*   Needs the ROS 2 plugin for GAMA (https://github.com/projet-tango/gama.plugin.ros), and the
*   middleware's ROS_DOMAIN_ID in the 'ROS domain' parameter (42 by default).
*   If the middleware runs with another namespace than /tango, change
*   'ns' below.
* Tags: ros, ros2, robots, tango, ros_moving, formation, choreography
*/
model choreography

global {
	// ------------------------------------------------------------------ the dancers
	string leader_name <- "robot1";
	string follower_name <- "robot2";
	float tempo <- 1.0;              // 1 = as written below, 0.5 = twice slower
	float top_speed <- 0.15;         // m/s, what the skill may ask the middleware

	// ------------------------------------------------------------------ the choreography, played in a loop
	//   caminata: amount = degrees travelled along the ronda
	//   giro:     amount = degrees the couple turns (negative = the other way)
	//   ocho:     amount = width of the eight, as a fraction of the field
	//   pausa:    amount unused
	list<string> figures <- ["caminata", "giro",  "caminata", "ocho", "caminata", "giro",   "pausa", "caminata", "ocho", "pausa"];
	list<float> durations <- [6.0,       8.0,     6.0,        9.0,    6.0,        8.0,      2.0,     6.0,        9.0,    2.0];   // seconds
	list<float> amounts <-   [50.0,      360.0,   50.0,       0.08,   50.0,       -360.0,   0.0,     30.0,       0.08,   0.0];
	float loop_duration <- sum(durations);
	float arc_per_loop <- 0.0;       // degrees of ronda per loop (computed at init)

	// the couple's geometry, as fractions of the field (set when the field is known)
	float ronda_x <- 0.28;           // half-width of the ronda / field width
	float ronda_y <- 0.22;           // half-height of the ronda / field height
	float embrace_ratio <- 0.18;     // distance between the partners / smaller side of the field

	// keeping in step
	float in_step <- 0.04;           // m: a robot this close to its place is in step
	float slack <- 0.06;             // m: beyond in_step + slack, the music stops until it catches up
	float anticipation <- 0.4;       // s: each robot aims where its place will be this much later

	// ------------------------------------------------------------------ the field, read from the middleware
	float field_w <- 1.5;            // m (replaced by the middleware's)
	float field_h <- 1.5;
	geometry shape <- rectangle(field_w, field_h) at_location {field_w / 2, field_h / 2};
	point floor_centre <- {field_w / 2, field_h / 2};
	float ronda_rx <- 0.0;
	float ronda_ry <- 0.0;
	float embrace <- 0.0;
	float unit <- 1.0;               // smaller side of the field (m)

	// ------------------------------------------------------------------ ROS
	// the ROS domain of the middleware (its ROS_DOMAIN_ID, shown in its interface): the plugin does not read
	// the ROS_DOMAIN_ID environment variable, a node joins the domain it is given (0 otherwise)
	int ros_domain <- 42;
	string ns <- "/tango";
	ros_node node <- ros_node("gama_choreography", ros_domain);
	ros_publisher requests <- ros_publisher(node, ros_topic(ns + "/requests", "std_msgs/msg/String"));
	ros_subscription world_state <- ros_subscription(node, ros_topic(ns + "/world/state", "std_msgs/msg/String"), 1);
	ros_subscription robots_state <- ros_subscription(node, ros_topic(ns + "/robots/state", "std_msgs/msg/String"), 1);
	// What a Tango robot is for the skill: commands to the middleware, poses from the middleware's camera.
	// Speeds and gains here are what GAMA asks; the robot's own limits and calibration stay in the middleware.
	string tango_robot <- ros_define_profile("tango_robot", [
		"domain"::ros_domain,
		"cmd_topic"::ns + "/robots/{name}/cmd_vel",
		"pose_topic"::ns + "/robots/{name}/pose",
		"pose_type"::"geometry_msgs/msg/PoseStamped",
		"odom_topic"::"",
		"max_speed"::0.3,
		"max_turn_rate"::150.0,
		"turn_gain"::2.5,
		"slowdown_gain"::2.5,        // goto slows down within 'speed / 2.5' m of its target
		"arrival"::0.01,
		"marker_scale"::[0.12, 0.08, 0.05]
	]);

	// ------------------------------------------------------------------ state
	float step <- 0.1 #s;
	string phase <- "connecting";    // connecting -> placing -> dancing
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
		create dancer(ros_name: leader_name, ros_profile: tango_robot, role: "leader") {
			myself.leader <- self;
		}
		create dancer(ros_name: follower_name, ros_profile: tango_robot, role: "follower") {
			myself.follower <- self;
		}
		write "Waiting for the field from the middleware on " + ns + "/world/state...";
	}

	// ------------------------------------------------------------------ the field: size, then place the GAMA world on it
	reflex connect when: phase = "connecting" {
		map<string, unknown> msg <- ros_read_latest(world_state);
		map<string, unknown> w <- msg = nil ? nil : map<string, unknown>(from_json(string(msg["data"])));
		// wait until the camera sees the field
		if w != nil and bool(w["valid"]) and length(list(w["bounds"])) >= 3 {
			list<list<float>> corners <- list<list<float>>(w["bounds"]);
			list<float> xs <- corners collect float(each[0]);
			list<float> ys <- corners collect float(each[1]);
			field_w <- max(xs) - min(xs);
			field_h <- max(ys) - min(ys);
			shape <- rectangle(field_w, field_h) at_location {field_w / 2, field_h / 2};
			// GAMA's (0, 0) is the top-left corner of the field; its centre sits on the middleware's
			string frame <- ros_world_frame(string(w["frame_id"]), {(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2});
			floor_centre <- {field_w / 2, field_h / 2};
			unit <- min([field_w, field_h]);
			ronda_rx <- ronda_x * field_w;
			ronda_ry <- ronda_y * field_h;
			embrace <- embrace_ratio * unit;
			write "Field " + (field_w with_precision 2) + " x " + (field_h with_precision 2) + " m, frame " + frame;

			// both partners to their starting marks, facing the line of dance; the middleware drives them there
			list<point> start <- couple_at(t: 0.0);
			float yaw <- -facing_at(t: 0.0) * #pi / 180.0;      // GAMA heading (deg, clockwise) -> ROS yaw (rad)
			map<string, unknown> a <- ros_point(start[0]);
			map<string, unknown> b <- ros_point(start[1]);
			map<string, unknown> targets <- [
				leader_name::["x"::a["x"], "y"::a["y"], "heading"::yaw],
				follower_name::["x"::b["x"], "y"::b["y"], "heading"::yaw]
			];
			bool sent <- ros_publish(requests, ["data"::to_json(["place"::targets, "frame"::"physical"])]);
			phase <- "placing";
			write "Placement requested";
		}
	}

	// ------------------------------------------------------------------ what the middleware says about each robot
	reflex read_robots {
		map<string, unknown> msg <- ros_read_latest(robots_state);
		if msg != nil {
			map<string, unknown> rs <- map<string, unknown>(map<string, unknown>(from_json(string(msg["data"])))["robots"]);
			ask dancer {
				if rs contains_key ros_name {
					map<string, unknown> s <- map<string, unknown>(rs[ros_name]);
					visible <- bool(s["visible"]);
					if s["goal"] != nil {
						goal_status <- string(map<string, unknown>(s["goal"])["status"]);
					}
				}
			}
		}
	}

	reflex wait_for_placement when: phase = "placing" {
		if dancer all_match (each.goal_status = "arrived") {
			phase <- "dancing";
			write "Both partners in place at cycle " + cycle + ": the music starts";
		} else if dancer one_matches (each.goal_status = "failed") {
			write "A partner could not reach its mark: " + ((dancer where (each.goal_status = "failed")) collect each.ros_name);
		}
	}

	// ------------------------------------------------------------------ the beat: runs while both are in step
	reflex music when: phase = "dancing" {
		list<point> places <- couple_at(t: beat);
		list<point> ahead <- couple_at(t: beat + anticipation * tempo);
		leader.spot <- places[0];
		follower.spot <- places[1];
		leader.aim <- ahead[0];
		follower.aim <- ahead[1];
		figure <- string(couple_state(t: beat)[4]);
		float worst <- max(dancer collect (each.visible ? each.location distance_to each.spot : in_step + slack));
		music_rate <- worst <= in_step ? 1.0 : max([0.0, 1.0 - (worst - in_step) / slack]);
		beat <- beat + step * tempo * music_rate;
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
							ocho_width <- amount * unit;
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
}

// A dancer is a robot: ros_moving binds it to the robot named ros_name, through the middleware.
species dancer skills: [ros_moving] {
	string role;
	bool visible <- false;
	string goal_status <- "";
	point spot;                      // where the choreography wants it now
	point aim;                       // where it will be asked to be shortly

	// The skill does the steering: goto computes a velocity command from where the robot is and where it
	// should go, and the middleware turns it into wheel commands. A step without an action sends a stop.
	reflex dance when: phase = "dancing" and aim != nil {
		do goto(target: aim, speed: top_speed);
	}

	aspect default {
		rgb c <- #lightgray;
		if visible {
			c <- role = "leader" ? #black : #crimson;
		}
		float r <- unit * 0.035;
		if phase = "dancing" and spot != nil {
			draw circle(r * 0.75) at: spot color: #transparent border: c;
			draw line([location, spot]) color: c;
		}
		draw circle(r) color: c border: #black;
		draw line([location, location + {cos(heading) * r * 1.6, sin(heading) * r * 1.6}]) color: #white width: 2;
		draw ros_name at: location + {-r, -r * 1.6} color: #black font: font("SansSerif", 12, #bold);
	}
}

experiment choreography type: gui {
	// GAMA must run in real time: the robots move in the real world
	float minimum_cycle_duration <- 0.1;
	parameter "ROS domain (the middleware's ROS_DOMAIN_ID)" var: ros_domain min: 0 max: 232;
	parameter "Leader robot" var: leader_name;
	parameter "Follower robot" var: follower_name;
	parameter "Tempo (1 = as written)" var: tempo min: 0.2 max: 1.5;
	parameter "Top speed (m/s)" var: top_speed min: 0.03 max: 0.3;
	parameter "Distance between partners (fraction of the field)" var: embrace_ratio min: 0.1 max: 0.3;

	user_command "Stop the dance" {
		ask world {
			phase <- "stopped";
		}
		ask dancer {
			do ros_stop();
		}
	}

	output {
		display "Dance floor" type: 2d background: #white {
			graphics "floor" {
				draw shape color: #whitesmoke border: #gray;
				if ronda_rx > 0 {
					list<point> pts <- [];
					loop a from: 0 to: 72 {
						pts <+ ronda_point(theta: a * 5.0);
					}
					draw line(pts) color: #lightgray;
				}
				if leader != nil and follower != nil {
					draw line([leader.location, follower.location]) color: music_rate < 1.0 ? #orange : #gray width: 1.5;
				}
				string caption <- figure;
				if phase = "connecting" {
					caption <- "waiting for the middleware";
				} else if phase = "placing" {
					caption <- "placing the partners";
				} else if phase = "stopped" {
					caption <- "stopped";
				} else if music_rate < 1.0 {
					caption <- figure + "  (the music waits)";
				}
				draw caption at: {unit * 0.03, unit * 0.06} color: #black font: font("SansSerif", 16, #bold);
			}
			species dancer aspect: default;
		}
		monitor "Phase" value: phase;
		monitor "Figure" value: figure;
		monitor "Beat (s)" value: beat with_precision 1;
		monitor "Music" value: music_rate with_precision 2;
		monitor "Distance between partners (m)" value: (leader.location distance_to follower.location) with_precision 3;
		monitor "Leader: speed sent (m/s)" value: leader.ros_cmd_speed with_precision 3;
		monitor "Follower: speed sent (m/s)" value: follower.ros_cmd_speed with_precision 3;
	}
}
